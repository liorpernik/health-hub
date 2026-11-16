// Phone photos are 3–12 MB. A label is still easy to read at 1600 px on its long side, so the photo
// is redrawn at that size as a JPEG before uploading: much faster on mobile data, and the AI is
// billed by image size. A smaller photo is kept at its size.
const MAX_SIDE = 1600;
const JPEG_QUALITY = 0.85;

export async function shrinkPhoto(file: File): Promise<Blob> {
  // Decodes the photo, already turned upright (phones store "rotate me" in the photo's EXIF data).
  const image = await createImageBitmap(file);
  const scale = Math.min(1, MAX_SIDE / Math.max(image.width, image.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(image.width * scale);
  canvas.height = Math.round(image.height * scale);
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Could not prepare the photo");
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  image.close(); // frees the full-size picture's memory

  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error("Could not prepare the photo"))),
      "image/jpeg",
      JPEG_QUALITY,
    );
  });
}
