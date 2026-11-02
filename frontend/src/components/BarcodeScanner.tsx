import { BarcodeDetector, prepareZXingModule } from "barcode-detector/ponyfill";
import { useEffect, useEffectEvent, useRef, useState, type FormEvent } from "react";
// Vite copies the barcode reader (WebAssembly) into our own build and gives us its URL,
// so scanning doesn't depend on a CDN.
import readerWasmUrl from "zxing-wasm/reader/zxing_reader.wasm?url";

prepareZXingModule({
  overrides: { locateFile: (path: string, prefix: string) => (path.endsWith(".wasm") ? readerWasmUrl : prefix + path) },
});

// The barcodes printed on food packages.
const FORMATS = ["ean_13", "ean_8", "upc_a", "upc_e"] as const;
// Same rule as the backend's path parameter.
const BARCODE_PATTERN = "[0-9]{8,14}";
// How often to look at the camera picture; often enough to feel instant, rarely enough to save battery.
const SCAN_EVERY_MS = 200;

type Props = { onClose: () => void; onDetected: (barcode: string) => void };

// Rendered only while scanning, so every scan starts fresh and closing it
// (unmounting) always turns the camera off.
export default function BarcodeScanner({ onClose, onDetected }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [typed, setTyped] = useState("");

  // Always calls the latest onDetected, without restarting the camera when it changes.
  const reportBarcode = useEffectEvent((barcode: string) => onDetected(barcode));

  useEffect(() => {
    dialogRef.current?.showModal();
  }, []);

  useEffect(() => {
    let stopped = false;
    let stream: MediaStream | null = null;
    let timer: number | undefined;
    const detector = new BarcodeDetector({ formats: [...FORMATS] });

    async function start() {
      // Browsers only offer the camera on https pages (and on localhost).
      if (!navigator.mediaDevices?.getUserMedia) {
        setCameraError("The camera only works on a secure (https) page. Type the barcode instead.");
        return;
      }
      try {
        // "environment" = the back camera on a phone.
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
      } catch {
        setCameraError("No camera access. Allow it in your browser's settings, or type the barcode.");
        return;
      }
      const video = videoRef.current;
      if (stopped || !video) {
        stream.getTracks().forEach((track) => track.stop()); // closed while we were asking
        return;
      }
      video.srcObject = stream;
      await video.play().catch(() => {});
      scan();
    }

    async function scan() {
      if (stopped || !videoRef.current) return;
      try {
        const [found] = await detector.detect(videoRef.current);
        if (found && !stopped) {
          stopped = true;
          reportBarcode(found.rawValue);
          return;
        }
      } catch {
        // A picture that couldn't be read (e.g. the video isn't ready yet): just try the next one.
      }
      timer = window.setTimeout(scan, SCAN_EVERY_MS);
    }

    start();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      stream?.getTracks().forEach((track) => track.stop()); // turns the camera light off
    };
  }, []);

  function handleTyped(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onDetected(typed);
  }

  return (
    <dialog
      ref={dialogRef}
      className="sheet scanner"
      aria-labelledby="scanner-title"
      onClose={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="sheet-body">
        <div className="sheet-header">
          <h2 id="scanner-title">Scan a barcode</h2>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>

        {cameraError ? (
          <p className="hint" role="alert">
            {cameraError}
          </p>
        ) : (
          <div className="scanner-view">
            {/* muted + playsInline: needed for iPhone to play the camera inside the page. */}
            <video ref={videoRef} muted playsInline aria-label="Camera" />
            <div className="scanner-frame" aria-hidden="true" />
          </div>
        )}

        <form className="sheet-footer" onSubmit={handleTyped}>
          <label className="field serving">
            <span className="field-label">Or type the barcode</span>
            <input
              inputMode="numeric"
              pattern={BARCODE_PATTERN}
              title="8 to 14 digits"
              value={typed}
              onChange={(event) => setTyped(event.target.value.trim())}
              placeholder="7290…"
              required
            />
          </label>
          <button type="submit" className="primary">
            Look up
          </button>
        </form>
      </div>
    </dialog>
  );
}
