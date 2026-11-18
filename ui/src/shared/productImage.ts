import type { ProductImage } from "../types";
// Only same-origin images published by product-sync under /media/products/ are rendered:
// a catalogue value can never make the browser load a third-party or script URL.
export function publishedImage(
  images?: ProductImage[] | null,
): ProductImage | undefined {
  const image = images?.[0];
  return image &&
    /^\/media\/products\/[\w-][\w.-]*\/[\w-][\w.-]*$/.test(image.url)
    ? image
    : undefined;
}
