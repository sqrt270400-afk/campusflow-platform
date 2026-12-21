export const photoGridSize = 4

export interface EvidencePhoto {
  id: number
  name: string
  preview: string
  masks: number[]
}

export function readEvidencePhoto(file: File, id: number): Promise<EvidencePhoto> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve({ id, name: file.name, preview: String(reader.result), masks: [] })
    reader.onerror = () => reject(new Error('无法读取本地照片'))
    reader.readAsDataURL(file)
  })
}

export async function encodeEvidencePhoto(photo: EvidencePhoto) {
  let dataUrl = photo.preview
  if (photo.masks.length) {
    const image = new Image()
    image.src = photo.preview
    await image.decode()
    const scale = Math.min(1, 1920 / Math.max(image.naturalWidth, image.naturalHeight))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale))
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale))
    const context = canvas.getContext('2d')
    if (!context) throw new Error('此浏览器无法处理照片遮挡')
    context.fillStyle = '#fff'
    context.fillRect(0, 0, canvas.width, canvas.height)
    context.drawImage(image, 0, 0, canvas.width, canvas.height)
    const cellWidth = canvas.width / photoGridSize
    const cellHeight = canvas.height / photoGridSize
    context.fillStyle = '#171717'
    for (const cell of photo.masks) {
      const left = (cell % photoGridSize) * cellWidth
      const top = Math.floor(cell / photoGridSize) * cellHeight
      context.fillRect(Math.floor(left), Math.floor(top), Math.ceil(left + cellWidth) - Math.floor(left), Math.ceil(top + cellHeight) - Math.floor(top))
    }
    dataUrl = canvas.toDataURL('image/jpeg', 0.8)
  }
  return { image_base64: dataUrl.slice(dataUrl.indexOf(',') + 1) }
}
