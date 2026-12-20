"use strict";

async function uploadPhoto(file) {
  if (!["image/jpeg","image/png","image/webp"].includes(file.type) || file.size>10000000)
    throw new Error("Use a JPEG, PNG or WebP up to 10 MB.");
  const source=await createImageBitmap(file);
  const canvas=document.createElement("canvas");
  const scale=Math.min(1,900/Math.max(source.width,source.height));
  canvas.width=Math.round(source.width*scale);
  canvas.height=Math.round(source.height*scale);
  canvas.getContext("2d").drawImage(source,0,0,canvas.width,canvas.height);
  source.close();
  const data=canvas.toDataURL("image/webp",.82).split(",")[1];
  if (data.length>400000) throw new Error("Please use a smaller image.");
  return data;
}
