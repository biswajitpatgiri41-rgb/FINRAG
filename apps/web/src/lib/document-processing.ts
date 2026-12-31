export interface ProcessedDocumentChunk {
  chunk_id: string;
  page_number: number;
  section: string | null;
  source_table_id: string | null;
  source_type: string;
  text: string;
}

export interface ProcessedDocument {
  originalFilename: string;
  mediaType: string;
  byteSize: number;
  checksumSha256: string;
  chunks: ProcessedDocumentChunk[];
}

async function sha256(bytes: ArrayBuffer): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

function textChunks(text: string, pageNumber = 1): ProcessedDocumentChunk[] {
  const normalized = text
    .replace(/\r/g, "")
    .replace(/[ \t]+\n/g, "\n")
    .trim();
  if (!normalized) return [];
  const pieces = normalized.match(/[^]{1,3000}(?=\s|$)|[^]{1,3000}/g) ?? [];
  return pieces.map((piece, index) => ({
    chunk_id: `browser-${pageNumber}-${index + 1}`,
    page_number: pageNumber,
    section: null,
    source_table_id: null,
    source_type: "document",
    text: piece.trim(),
  }));
}

async function pdfChunks(file: File): Promise<ProcessedDocumentChunk[]> {
  const pdfjs = await import("pdfjs-dist/legacy/build/pdf.mjs");
  pdfjs.GlobalWorkerOptions.workerSrc = new URL(
    "pdfjs-dist/build/pdf.worker.mjs",
    import.meta.url,
  ).toString();
  const task = pdfjs.getDocument({
    data: new Uint8Array(await file.arrayBuffer()),
  });
  const pdf = await task.promise;
  const chunks: ProcessedDocumentChunk[] = [];
  for (let pageNumber = 1; pageNumber <= pdf.numPages; pageNumber += 1) {
    const page = await pdf.getPage(pageNumber);
    const content = await page.getTextContent();
    const text = content.items.map((item) => ("str" in item ? item.str : "")).join(" ");
    if (text.trim()) {
      chunks.push(...textChunks(text, pageNumber));
    } else {
      try {
        const { createWorker } = await import("tesseract.js");
        const worker = await createWorker("eng");
        const viewport = page.getViewport({ scale: 1.5 });
        const canvas = document.createElement("canvas");
        canvas.width = Math.ceil(viewport.width);
        canvas.height = Math.ceil(viewport.height);
        const context = canvas.getContext("2d");
        if (context) {
          await page.render({ canvas: canvas, canvasContext: context, viewport }).promise;
          const result = await worker.recognize(canvas);
          chunks.push(...textChunks(result.data.text, pageNumber));
        }
        await worker.terminate();
      } catch {
        // OCR is optional; preserve the document metadata even when a scanned page cannot be read.
      }
    }
  }
  return chunks;
}

async function spreadsheetChunks(file: File): Promise<ProcessedDocumentChunk[]> {
  const ExcelJS = await import("exceljs");
  const workbook = new ExcelJS.Workbook();
  await workbook.xlsx.load(await file.arrayBuffer());
  const chunks: ProcessedDocumentChunk[] = [];
  workbook.eachSheet((sheet, sheetIndex) => {
    sheet.eachRow((row, rowNumber) => {
      const values = row.values as unknown[];
      const text = values
        .slice(1)
        .map((value) => {
          if (value === null || value === undefined) return "";
          if (typeof value === "object" && "text" in value)
            return String((value as { text: unknown }).text);
          return String(value);
        })
        .join("\t");
      if (!text.trim()) return;
      chunks.push({
        chunk_id: `sheet-${sheetIndex}-row-${rowNumber}`,
        page_number: sheetIndex,
        section: sheet.name,
        source_table_id: `sheet:${sheet.name}:row:${rowNumber}`,
        source_type: "spreadsheet",
        text,
      });
    });
  });
  return chunks;
}

async function docxChunks(file: File): Promise<ProcessedDocumentChunk[]> {
  const mammoth = await import("mammoth");
  const result = await mammoth.extractRawText({ arrayBuffer: await file.arrayBuffer() });
  return textChunks(result.value);
}

export async function processDocumentFile(file: File): Promise<ProcessedDocument> {
  const bytes = await file.arrayBuffer();
  const checksumSha256 = await sha256(bytes);
  const lowerName = file.name.toLowerCase();
  let chunks: ProcessedDocumentChunk[] = [];
  if (file.type === "application/pdf" || lowerName.endsWith(".pdf")) {
    chunks = await pdfChunks(file);
  } else if (lowerName.endsWith(".xlsx") || lowerName.endsWith(".xls")) {
    chunks = await spreadsheetChunks(file);
  } else if (lowerName.endsWith(".docx")) {
    chunks = await docxChunks(file);
  } else if (
    file.type.startsWith("text/") ||
    lowerName.endsWith(".csv") ||
    lowerName.endsWith(".txt")
  ) {
    chunks = textChunks(await file.text());
  } else {
    throw new Error("Unsupported document type");
  }
  return {
    originalFilename: file.name,
    mediaType: file.type || "application/octet-stream",
    byteSize: file.size,
    checksumSha256,
    chunks,
  };
}

function openIndexedDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("finrag-device-documents", 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains("documents"))
        db.createObjectStore("documents", { keyPath: "id" });
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function saveOriginalDocument(
  workspaceId: string,
  documentId: string,
  file: File,
): Promise<void> {
  const db = await openIndexedDb();
  const bytes = await file.arrayBuffer();
  await new Promise<void>((resolve, reject) => {
    const transaction = db.transaction("documents", "readwrite");
    transaction.objectStore("documents").put({
      id: `${workspaceId}:${documentId}`,
      workspaceId,
      documentId,
      filename: file.name,
      mediaType: file.type,
      bytes,
      savedAt: new Date().toISOString(),
    });
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error);
  });
  db.close();
}
