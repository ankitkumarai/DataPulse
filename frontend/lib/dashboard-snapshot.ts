import { ApiError } from "./api";
import { loadPlotly } from "./plotly";
import type { PdfDownload } from "./export-api";

// One custom-sized PDF page preserves the canvas instead of repacking it into A4 rows.
export function imagePdf(
  jpeg: Uint8Array,
  width: number,
  height: number,
): Blob {
  const encoder = new TextEncoder();
  const chunks: Uint8Array[] = [];
  const offsets = [0];
  let length = 0;
  const append = (value: string | Uint8Array) => {
    const bytes = typeof value === "string" ? encoder.encode(value) : value;
    chunks.push(bytes);
    length += bytes.length;
  };
  const object = (id: number, body: string) => {
    offsets[id] = length;
    append(id + " 0 obj\n" + body + "\nendobj\n");
  };
  append("%PDF-1.4\n");
  object(1, "<< /Type /Catalog /Pages 2 0 R >>");
  object(2, "<< /Type /Pages /Kids [3 0 R] /Count 1 >>");
  const scale = Math.min(0.75, 14000 / Math.max(width, height));
  const w = width * scale,
    h = height * scale;
  object(
    3,
    `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${w} ${h}] /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>`,
  );
  offsets[4] = length;
  append(`4 0 obj
<< /Type /XObject /Subtype /Image /Width ${width} /Height ${height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${jpeg.length} >>
stream
`);
  append(jpeg);
  append("\nendstream\nendobj\n");
  const commands = `q ${w} 0 0 ${h} 0 0 cm /Im0 Do Q
`;
  object(
    5,
    `<< /Length ${encoder.encode(commands).length} >>
stream
${commands}endstream`,
  );
  const xref = length;
  append("xref\n0 6\n0000000000 65535 f \n");
  for (let i = 1; i <= 5; i++)
    append(String(offsets[i]).padStart(10, "0") + " 00000 n \n");
  append(`trailer
<< /Size 6 /Root 1 0 R >>
startxref
${xref}
%%EOF
`);
  return new Blob(chunks as BlobPart[], { type: "application/pdf" });
}

export async function snapshotDashboard(
  root: HTMLElement,
  name: string,
  description: string,
  signal: AbortSignal,
  metadata: { datasetName: string; version: number },
): Promise<PdfDownload> {
  await document.fonts.ready;
  const plotly = await loadPlotly();
  signal.throwIfAborted();
  const bounds = root.getBoundingClientRect();
  const cards = [...root.querySelectorAll<HTMLElement>(".dashboard-widget")];
  const width = Math.ceil(bounds.width);
  if (!width) throw new ApiError(409, "Open the dashboard before exporting.");
  const output = document.createElement("canvas");
  const ctx = output.getContext("2d");
  if (!ctx)
    throw new ApiError(500, "Your browser could not create the dashboard PDF.");
  const font = getComputedStyle(root).fontFamily;
  ctx.font = `14px ${font}`;
  const lines: string[] = [];
  for (const paragraph of description.split("\n")) {
    let line = "";
    for (const word of paragraph.split(/\s+/)) {
      const next = line ? line + " " + word : word;
      if (line && ctx.measureText(next).width > width - 32) {
        lines.push(line);
        line = word;
      } else line = next;
    }
    if (line) lines.push(line);
  }
  const tags = [
    "Dashboard report",
    "Original data",
    cards.length + " charts",
    "Saved version " + metadata.version,
  ];
  ctx.font = `600 11px ${font}`;
  const badges: { label: string; x: number; y: number; width: number }[] = [];
  let badgeX = 12,
    badgeY = 148 + lines.length * 20;
  for (const label of tags) {
    const badgeWidth = Math.min(width - 24, ctx.measureText(label).width + 22);
    if (badgeX > 12 && badgeX + badgeWidth > width - 12) {
      badgeX = 12;
      badgeY += 32;
    }
    badges.push({ label, x: badgeX, y: badgeY, width: badgeWidth });
    badgeX += badgeWidth + 8;
  }
  const header = badgeY + 52;
  const height = Math.ceil(
    header +
      Math.max(
        80,
        ...cards.map(
          (card) => card.getBoundingClientRect().bottom - bounds.top,
        ),
      ) +
      76,
  );
  const scale = Math.min(
    2,
    16000 / Math.max(width, height),
    Math.sqrt(24_000_000 / (width * height)),
  );
  output.width = Math.ceil(width * scale);
  output.height = Math.ceil(height * scale);
  ctx.scale(scale, scale);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);
  ctx.fillStyle = "#146e61";
  ctx.fillRect(0, 0, width, 5);
  ctx.font = `700 18px ${font}`;
  ctx.fillText("DataForge-AI", 12, 34);
  ctx.fillStyle = "#607774";
  ctx.font = `10px ${font}`;
  const generated = new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Asia/Kolkata",
  }).format(new Date());
  ctx.fillText("Generated " + generated + " IST", 12, 53, width - 24);
  ctx.strokeStyle = "#dbe5df";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(12, 66);
  ctx.lineTo(width - 12, 66);
  ctx.stroke();
  ctx.fillStyle = "#17312e";
  ctx.font = `600 22px ${font}`;
  ctx.fillText(name, 12, 96, width - 24);
  ctx.fillStyle = "#607774";
  ctx.font = `12px ${font}`;
  ctx.fillText("Dataset: " + metadata.datasetName, 12, 118, width - 24);
  ctx.font = `14px ${font}`;
  lines.forEach((line, i) => ctx.fillText(line, 12, 140 + i * 20));
  for (const badge of badges) {
    ctx.fillStyle = "#edf5f1";
    ctx.beginPath();
    ctx.roundRect(badge.x, badge.y, badge.width, 24, 6);
    ctx.fill();
    ctx.fillStyle = "#146e61";
    ctx.font = `600 11px ${font}`;
    ctx.fillText(badge.label, badge.x + 11, badge.y + 16, badge.width - 22);
  }
  ctx.strokeStyle = "#dbe5df";
  ctx.beginPath();
  ctx.moveTo(12, height - 48);
  ctx.lineTo(width - 12, height - 48);
  ctx.stroke();
  ctx.fillStyle = "#607774";
  ctx.font = `11px ${font}`;
  ctx.fillText("Created with DataForge-AI", 12, height - 25, width - 100);
  ctx.textAlign = "right";
  ctx.fillText("Page 1 of 1", width - 12, height - 25);
  ctx.textAlign = "left";
  for (const card of cards) {
    signal.throwIfAborted();
    const plot = card.querySelector<HTMLElement>(".plot");
    if (!plot || plot.dataset.plotState !== "ready")
      throw new ApiError(
        409,
        "Wait for all charts to finish loading, then retry export.",
      );
    const rect = card.getBoundingClientRect();
    const style = getComputedStyle(card);
    const x = rect.left - bounds.left,
      y = header + rect.top - bounds.top;
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(
      x,
      y,
      rect.width,
      rect.height,
      parseFloat(style.borderRadius) || 0,
    );
    ctx.clip();
    ctx.fillStyle = style.backgroundColor;
    ctx.fillRect(x, y, rect.width, rect.height);
    const title = card.querySelector<HTMLElement>(
      ".widget-title, .widget-title-input",
    );
    if (title) {
      const t = title.getBoundingClientRect(),
        ts = getComputedStyle(title);
      ctx.fillStyle = ts.color;
      ctx.font = `${ts.fontWeight} ${ts.fontSize} ${ts.fontFamily}`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(
        title instanceof HTMLInputElement
          ? title.value
          : (title.textContent ?? ""),
        t.left - bounds.left + t.width / 2,
        header + t.top - bounds.top + t.height / 2,
        t.width - 12,
      );
    }
    const p = plot.getBoundingClientRect();
    const url = await plotly.toImage(plot, {
      format: "png",
      width: Math.max(1, Math.round(p.width)),
      height: Math.max(1, Math.round(p.height)),
      scale: Math.max(1, scale),
    });
    const image = new Image();
    image.src = url;
    await image.decode();
    signal.throwIfAborted();
    ctx.drawImage(
      image,
      p.left - bounds.left,
      header + p.top - bounds.top,
      p.width,
      p.height,
    );
    ctx.restore();
    ctx.beginPath();
    ctx.roundRect(
      x + 0.5,
      y + 0.5,
      Math.max(0, rect.width - 1),
      Math.max(0, rect.height - 1),
      parseFloat(style.borderRadius) || 0,
    );
    ctx.strokeStyle = style.borderColor;
    ctx.lineWidth = parseFloat(style.borderWidth) || 1;
    ctx.stroke();
  }
  const encoded = output.toDataURL("image/jpeg", 0.96).split(",")[1];
  const jpeg = Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0));
  const blob = imagePdf(jpeg, output.width, output.height);
  if (blob.size > 20 * 1024 * 1024)
    throw new ApiError(
      413,
      "This dashboard PDF is too large. Try fewer charts.",
    );
  return {
    blob,
    filename:
      "dataforge-ai-" +
      (name.replace(/[^a-zA-Z0-9_-]+/g, "-").slice(0, 64) || "dashboard") +
      ".pdf",
  };
}
