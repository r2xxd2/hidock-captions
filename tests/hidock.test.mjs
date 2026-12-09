import assert from "node:assert/strict";
import test from "node:test";
import { Jensen, mixPcm } from "../static/hidock.js";

function frame(command, sequence, payload) {
  const result = new Uint8Array(12 + payload.length);
  const view = new DataView(result.buffer);
  view.setUint16(0, 0x1234);
  view.setUint16(2, command);
  view.setUint32(4, sequence);
  view.setUint32(8, payload.length);
  result.set(payload, 12);
  return result;
}

test("USB reader reassembles fragmented frames and rejects stale replies", async () => {
  let client;
  const fake = {
    transferOut: async (endpoint, request) => {
      assert.equal(endpoint, 1);
      const view = new DataView(request.buffer);
      assert.equal(view.getUint16(2), 34);
      assert.equal(view.getUint32(8), 0);
      const tag = view.getUint32(4);
      const stale = frame(34, tag + 1, Uint8Array.of(99));
      const next = frame(34, tag, Uint8Array.of(1, 2, 3));
      client.accept(stale);
      client.accept(next.subarray(0, 6));
      client.accept(next.subarray(6, 13));
      client.accept(next.subarray(13));
      return { status: "ok", bytesWritten: request.length };
    },
  };
  client = new Jensen(fake);
  assert.deepEqual(await client.request(34), Uint8Array.of(1, 2, 3));
});

test("PCM keeps either lane and clips a loud mix to signed 16 bits", () => {
  const packet = new Uint8Array(24);
  const view = new DataView(packet.buffer);
  [1000, 0, 0, -800, 27000, 27000, -25000, -25000].forEach((sample, index) => {
    view.setInt16(8 + index * 2, sample, true);
  });
  const mono = new DataView(mixPcm(packet).buffer);
  assert.deepEqual([0, 1, 2, 3].map(i => mono.getInt16(i * 2, true)), [1000, -800, 32767, -32768]);
  assert.throws(() => mixPcm(packet.subarray(0, 23)), /incomplete/);
});
