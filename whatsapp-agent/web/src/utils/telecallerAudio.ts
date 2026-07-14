// Mic capture + WAV plumbing for the AI Telecaller page. Ported from the
// telecaller's standalone dashboard (telecaller/public/app.js) so both UIs
// speak the same 16kHz mono PCM WAV to POST /api/web-demo.

export type MicSession = {
  stop: () => Promise<Float32Array | null>; // resolves merged samples (or null if too short)
  cancel: () => void;
  sampleRate: number;
};

/** Open the mic and start collecting Float32 PCM until stop() is called. */
export async function startMic(): Promise<MicSession> {
  const mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const audioCtx = new AudioContext();
  const sampleRate = audioCtx.sampleRate;
  const source = audioCtx.createMediaStreamSource(mediaStream);
  const processor = audioCtx.createScriptProcessor(4096, 1, 1);
  const chunks: Float32Array[] = [];
  let live = true;

  processor.onaudioprocess = (e) => {
    if (live) chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  };
  source.connect(processor);
  processor.connect(audioCtx.destination);

  const teardown = () => {
    live = false;
    try {
      processor.disconnect();
      source.disconnect();
      mediaStream.getTracks().forEach((t) => t.stop());
      void audioCtx.close();
    } catch {
      /* already closed */
    }
  };

  return {
    sampleRate,
    cancel: teardown,
    stop: async () => {
      teardown();
      const total = chunks.reduce((n, c) => n + c.length, 0);
      if (total < sampleRate * 0.3) return null; // <300ms — a blip, not speech
      const merged = new Float32Array(total);
      let off = 0;
      for (const c of chunks) {
        merged.set(c, off);
        off += c.length;
      }
      return merged;
    },
  };
}

/** Average-pool downsample (matches the telecaller dashboard's algorithm). */
export function downsample(buffer: Float32Array, fromRate: number, toRate: number): Float32Array {
  if (toRate >= fromRate) return buffer;
  const ratio = fromRate / toRate;
  const outLen = Math.floor(buffer.length / ratio);
  const out = new Float32Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.floor((i + 1) * ratio);
    let sum = 0;
    let count = 0;
    for (let j = start; j < end && j < buffer.length; j++) {
      sum += buffer[j];
      count++;
    }
    out[i] = count ? sum / count : 0;
  }
  return out;
}

/** Encode mono Float32 PCM as a 16-bit WAV blob. */
export function encodeWav(float32: Float32Array, sampleRate: number): Blob {
  const buffer = new ArrayBuffer(44 + float32.length * 2);
  const view = new DataView(buffer);
  const writeStr = (off: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + float32.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, float32.length * 2, true);
  let off = 44;
  for (let i = 0; i < float32.length; i++) {
    const s = Math.max(-1, Math.min(1, float32[i]));
    view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    off += 2;
  }
  return new Blob([view], { type: "audio/wav" });
}

export function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve) => {
    const reader = new FileReader();
    reader.onloadend = () => resolve(String(reader.result).split(",")[1] ?? "");
    reader.readAsDataURL(blob);
  });
}

/** Play a base64 WAV; resolves when playback finishes (or immediately on error). */
export function playBase64Wav(b64: string | null, el: HTMLAudioElement): Promise<void> {
  return new Promise((resolve) => {
    if (!b64) return resolve();
    el.src = "data:audio/wav;base64," + b64;
    el.onended = () => resolve();
    el.onerror = () => resolve();
    el.play().catch(() => resolve());
  });
}
