export async function pickMicrophone() {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true },
  });
  let context;

  return {
    name: stream.getAudioTracks()[0].label || "Microphone",

    async start(onPcm) {
      context = new AudioContext({ sampleRate: 16000 });
      await context.audioWorklet.addModule("/static/pcm-worklet.js");
      const pcm = new AudioWorkletNode(context, "mono-pcm", { numberOfOutputs: 0 });
      pcm.port.onmessage = event => onPcm(new Uint8Array(event.data));
      context.createMediaStreamSource(stream).connect(pcm);
      await context.resume();
    },

    async stop() {
      for (const track of stream.getTracks()) track.stop();
      await context?.close();
    },
  };
}
