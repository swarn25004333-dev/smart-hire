import * as pdfjsLib from 'pdfjs-dist'

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).toString()

const MAX_OCR_PAGES = 3
const MIN_TEXT_CHARS = 80

/**
 * If a PDF is scanned/image-only (little or no selectable text), run OCR in the
 * browser with Tesseract.js and return a plain-text File so the backend does
 * not have to load heavy OCR models into limited server RAM.
 */
export async function extractTextOrOcrPdf(file: File): Promise<File> {
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    return file
  }

  try {
    const buffer = await file.arrayBuffer()
    const pdf = await pdfjsLib.getDocument({ data: buffer }).promise

    const textParts: string[] = []
    for (let pageNum = 1; pageNum <= pdf.numPages; pageNum++) {
      const page = await pdf.getPage(pageNum)
      const content = await page.getTextContent()
      const pageText = content.items
        .map((item) => ('str' in item ? item.str : ''))
        .join(' ')
      textParts.push(pageText)
    }

    const combinedText = textParts.join('\n').trim()
    if (combinedText.replace(/\s+/g, '').length >= MIN_TEXT_CHARS) {
      return file
    }

    console.log(`Scanned PDF detected (${file.name}); running browser OCR...`)
    const { createWorker } = await import('tesseract.js')
    const worker = await createWorker('eng')
    const ocrPages: string[] = []

    try {
      const pageLimit = Math.min(pdf.numPages, MAX_OCR_PAGES)
      for (let pageNum = 1; pageNum <= pageLimit; pageNum++) {
        const page = await pdf.getPage(pageNum)
        const viewport = page.getViewport({ scale: 2.0 })
        const canvas = document.createElement('canvas')
        canvas.width = Math.ceil(viewport.width)
        canvas.height = Math.ceil(viewport.height)
        const ctx = canvas.getContext('2d')
        if (!ctx) continue

        await page.render({ canvasContext: ctx, viewport, canvas }).promise
        const { data } = await worker.recognize(canvas)
        if (data.text?.trim()) {
          ocrPages.push(data.text.trim())
        }
        canvas.width = 0
        canvas.height = 0
      }
    } finally {
      await worker.terminate()
    }

    const ocrText = ocrPages.join('\n\n').trim()
    if (ocrText.replace(/\s+/g, '').length >= 40) {
      const txtName = file.name.replace(/\.pdf$/i, '.txt')
      return new File([ocrText], txtName, { type: 'text/plain' })
    }
  } catch (err) {
    console.warn('Browser PDF OCR fallback failed, sending original file:', err)
  }

  return file
}
