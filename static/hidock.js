// Jensen framing and live PCM layout follow HiDock Next 2.0. See NOTICE.
const HEADER = 12;
const MAGIC = 0x1234;
const MAX_REPLY = 32_768;
const INFO = 1;
const CONTROL = 33;
const PCM = 34;
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

const FILTERS = [0x10d6, 0x3887].flatMap(vendorId =>
  [0xaf0d, 0xb00d, 0x0101, 0x0103].map(productId => ({ vendorId, productId })));

export class Jensen {
  constructor(device) {
    this.device = device;
    this.tag = 0;
    this.pending = null;
    this.carry = new Uint8Array();
    this.reading = false;
    this.error = null;
  }

  async open() {
    await this.device.open();
    await this.device.selectConfiguration(1);
    await this.device.claimInterface(0);
    await this.device.selectAlternateInterface(0, 0);
    this.reading = true;
    void this.read();
    await delay(300);

    const info = await this.request(INFO);
    if (info.length < 17 || info.length > 20) {
      throw new Error("The dock returned an invalid firmware version.");
    }
    const version = new DataView(info.buffer, info.byteOffset).getUint32(0);
    const minimum = version >= 0x061007 ? 0x061100 : 0x060300;
    if (version < minimum || version > 0x06ffff) {
      throw new Error(`Firmware ${[...info.slice(1, 4)].join(".")} is outside this H1E streaming version range.`);
    }
    return [...info.slice(1, 4)].join(".");
  }

  async close() {
    this.reading = false;
    this.fail(new Error("The dock connection closed."));
    if (this.device.opened) await this.device.close();
  }

  fail(error) {
    this.error = error;
    this.pending?.reject(error);
  }

  async read() {
    try {
      while (this.reading) {
        const { status, data } = await this.device.transferIn(2, 8192);
        if (!this.reading) break;
        if (status !== "ok" || !data) throw new Error("The dock stopped sending USB data.");
        this.accept(new Uint8Array(data.buffer, data.byteOffset, data.byteLength));
      }
    } catch (error) {
      if (this.reading) this.fail(error);
    }
  }

  accept(chunk) {
    const packet = new Uint8Array(this.carry.length + chunk.length);
    packet.set(this.carry);
    packet.set(chunk, this.carry.length);
    const view = new DataView(packet.buffer);
    let offset = 0;
    while (packet.length - offset >= HEADER) {
      if (view.getUint16(offset) !== MAGIC) {
        throw new Error("Unexpected USB frame from the dock.");
      }
      const length = view.getUint32(offset + 8);
      if (length > MAX_REPLY) throw new Error("The dock sent an oversized USB frame.");
      const end = offset + HEADER + length;
      if (end > packet.length) break;

      const pending = this.pending;
      if (pending?.command === view.getUint16(offset + 2) &&
          pending.tag === view.getUint32(offset + 4)) {
        pending.resolve(packet.subarray(offset + HEADER, end));
      }
      offset = end;
    }
    this.carry = packet.subarray(offset);
  }

  async request(command, body = new Uint8Array()) {
    if (this.error) throw this.error;
    if (this.pending) throw new Error("Only one dock command can run at a time.");

    const tag = this.tag++ >>> 0;
    const frame = new Uint8Array(HEADER + body.length);
    const header = new DataView(frame.buffer);
    header.setUint16(0, MAGIC);
    header.setUint16(2, command);
    header.setUint32(4, tag);
    header.setUint32(8, body.length);
    frame.set(body, HEADER);

    let timeout;
    const reply = new Promise((resolve, reject) => {
      this.pending = { command, tag, resolve, reject };
      timeout = setTimeout(() => {
        this.fail(new Error("The dock did not respond. Close HiNotes and reconnect the H1E."));
      }, 2500);
    });
    const write = this.device.transferOut(1, frame).then(result => {
      if (result.status !== "ok" || result.bytesWritten !== frame.length) {
        throw new Error("Could not send a command to the dock.");
      }
    });
    try {
      const [data] = await Promise.all([reply, write]);
      return data;
    } catch (error) {
      this.fail(error);
      throw error;
    } finally {
      clearTimeout(timeout);
      this.pending = null;
    }
  }

  async streamState(start) {
    const reply = await this.request(CONTROL, Uint8Array.of(0, 0, 0, start ? 1 : 0, 0, 0, 0, start ? 2 : 0));
    if (reply.length !== 1 || reply[0] !== 0) {
      throw new Error(start ? "The dock rejected live streaming." : "The dock did not acknowledge stop.");
    }
  }
}

export function mixPcm(body) {
  if (body.length <= 8) return new Uint8Array();
  if ((body.length - 8) % 4) throw new Error("The dock sent incomplete stereo samples.");
  const source = new DataView(body.buffer, body.byteOffset, body.byteLength);
  const mono = new Uint8Array((body.length - 8) / 2);
  const destination = new DataView(mono.buffer);
  for (let i = 8, j = 0; i < body.length; i += 4, j += 2) {
    const lane0 = source.getInt16(i, true);
    const lane1 = source.getInt16(i + 2, true);
    destination.setInt16(j, Math.max(-32768, Math.min(32767, lane0 + lane1)), true);
  }
  return mono;
}

export async function pickHiDock() {
  const { usb } = navigator;
  if (!usb) throw new Error("Open this page in Chrome or Edge for HiDock USB access.");
  const permitted = (await usb.getDevices()).filter(device =>
    FILTERS.some(({ vendorId, productId }) => device.vendorId === vendorId && device.productId === productId)
  );
  const device = permitted.length === 1 ? permitted[0] : await usb.requestDevice({ filters: FILTERS });
  const client = new Jensen(device);
  try {
    const version = await client.open();
    return new HiDockCapture(client, version);
  } catch (error) {
    await client.close().catch(() => {});
    if (error.name === "NetworkError") {
      throw new Error("Could not claim the H1E. Close HiNotes and any other HiDock app, then try again.");
    }
    throw error;
  }
}

class HiDockCapture {
  constructor(client, version) {
    this.client = client;
    this.name = `HiDock H1E · ${version}`;
    this.running = false;
    this.started = false;
  }

  async start(onPcm, onError) {
    await this.client.streamState(true);
    this.started = true;
    this.running = true;
    this.polling = this.poll(onPcm).catch(onError);
  }

  async poll(onPcm) {
    while (this.running) {
      const body = await this.client.request(PCM);
      const mono = mixPcm(body);
      if (mono.length) onPcm(mono);
      if (this.running) await delay(mono.length ? 50 : 100);
    }
  }

  async stop() {
    this.running = false;
    try {
      await this.polling;
      if (this.started) await this.client.streamState(false);
    } finally {
      await this.client.close();
    }
  }
}
