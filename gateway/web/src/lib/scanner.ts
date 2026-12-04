// Minimal typing for the BarcodeDetector API (Chromium on Android, macOS, ChromeOS).
interface DetectedBarcode {
  rawValue: string;
}
interface BarcodeDetectorInstance {
  detect(source: ImageBitmapSource): Promise<DetectedBarcode[]>;
}
interface BarcodeDetectorCtor {
  new (opts: { formats: string[] }): BarcodeDetectorInstance;
}

const Detector = (globalThis as unknown as { BarcodeDetector?: BarcodeDetectorCtor }).BarcodeDetector;

export const canDecodeQr = Boolean(Detector);
export const canUseCamera = canDecodeQr && Boolean(navigator.mediaDevices?.getUserMedia);

function detector(): BarcodeDetectorInstance {
  if (!Detector) throw new Error("This browser can’t read QR codes. Paste the code instead.");
  return new Detector({ formats: ["qr_code"] });
}

export async function decodeImageFile(file: File): Promise<string | null> {
  const codes = await detector().detect(await createImageBitmap(file));
  return codes[0]?.rawValue ?? null;
}

/** Scans frames from a playing <video> until a QR code is found or `signal` aborts. */
export async function scanVideo(video: HTMLVideoElement, signal: AbortSignal): Promise<string | null> {
  const d = detector();
  while (!signal.aborted) {
    if (video.readyState >= 2) {
      const codes = await d.detect(video).catch(() => []);
      if (codes[0]?.rawValue) return codes[0].rawValue;
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  return null;
}
