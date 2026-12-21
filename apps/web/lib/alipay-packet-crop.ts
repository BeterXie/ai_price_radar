// Only the cropped PNG leaves the browser. The rest of the poster can include
// unrelated copy, so sample just inside a narrow margin around the code.
export async function cropPacketPng(file: File): Promise<string> {
  if (!["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 8 * 1024 * 1024) {
    throw new Error("请选择 8 MB 以内的 PNG、JPG 或 WebP 图片。");
  }
  const { default: readQr } = await import("jsqr");
  const image = await createImageBitmap(file).catch(() => null);
  if (!image) throw new Error("图片无法打开，请换一张清晰的二维码图片。");
  const canvas = document.createElement("canvas");
  const scale = Math.min(1, 1600 / Math.max(image.width, image.height));
  canvas.width = Math.max(1, Math.round(image.width * scale));
  canvas.height = Math.max(1, Math.round(image.height * scale));
  const context = canvas.getContext("2d", { alpha: false, willReadFrequently: true });
  if (!context) {
    image.close();
    throw new Error("当前浏览器无法读取图片。");
  }
  function read(ctx: CanvasRenderingContext2D) {
    const { width, height } = ctx.canvas;
    return readQr(ctx.getImageData(0, 0, width, height).data, width, height);
  }
  context.fillStyle = "#fff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  image.close();
  const code = read(context);
  if (!code) throw new Error("没有识别到二维码，请上传清晰、完整的活动码。");

  const { topLeftCorner, topRightCorner, bottomLeftCorner, bottomRightCorner } = code.location;
  const corners = [topLeftCorner, topRightCorner, bottomLeftCorner, bottomRightCorner];
  const xs = corners.map((p) => p.x);
  const ys = corners.map((p) => p.y);
  const left = Math.min(...xs);
  const top = Math.min(...ys);
  const width = Math.max(...xs) - left;
  const height = Math.max(...ys) - top;
  const side = Math.max(width, height) * 1.04;
  const crop = document.createElement("canvas");
  crop.width = crop.height = 384;
  const out = crop.getContext("2d", { alpha: false })!;
  out.fillStyle = "#fff";
  out.fillRect(0, 0, 384, 384);
  out.drawImage(canvas, left + (width - side) / 2, top + (height - side) / 2, side, side, 36, 36, 312, 312);
  const result = read(out);
  if (!result || result.binaryData.join() !== code.binaryData.join()) {
    throw new Error("裁切后无法确认二维码内容，请换一张正对二维码的清晰图片。");
  }
  const png = crop.toDataURL("image/png").split(",")[1];
  if (png.length > 400_000) throw new Error("图片内容过于复杂，请上传纯色背景的二维码。");
  return png;
}
