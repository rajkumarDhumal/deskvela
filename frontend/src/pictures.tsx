import { useEffect, useState } from 'react'
import type { Api } from './api'

export const MOST = 4 // in one message
const LONGEST = 1568 // more is not used by the models
export const LOOK = 'What do you see in this picture?' // if nothing was written

export const picturesIn = (data: DataTransfer | null) =>
  [...(data?.files ?? [])].filter((file) => file.type.startsWith('image/'))

/** Makes a picture smaller. Drawing it anew also leaves out what is hidden in the file, such as the
 * place where a photo was taken. */
export async function toPicture(file: Blob): Promise<string> {
  const image = await createImageBitmap(file)
  const scale = Math.min(1, LONGEST / Math.max(image.width, image.height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(image.width * scale))
  canvas.height = Math.max(1, Math.round(image.height * scale))
  const context = canvas.getContext('2d')
  if (!context) throw new Error('No canvas')
  context.fillStyle = 'white' // behind transparent parts
  context.fillRect(0, 0, canvas.width, canvas.height)
  context.drawImage(image, 0, 0, canvas.width, canvas.height)
  image.close()
  return canvas.toDataURL('image/jpeg', 0.9)
}

/** `source` is a data URL, or the number of a stored picture. */
export function Shown({ api, source }: { api: Api; source: string }) {
  const [loaded, setLoaded] = useState<string | null>(null)
  const [large, setLarge] = useState(false)
  useEffect(() => {
    if (source.startsWith('data:')) return
    let wanted = true
    api.picture(source).then((url) => wanted && setLoaded(url), () => undefined)
    return () => {
      wanted = false
    }
  }, [api, source])
  const url = source.startsWith('data:') ? source : loaded
  return (
    <button
      type="button"
      className={large ? 'picture large' : 'picture'}
      title={large ? 'Make it smaller' : 'Make it larger'}
      onClick={() => setLarge(!large)}
    >
      {url ? <img src={url} alt="Picture" /> : 'Picture'}
    </button>
  )
}

export function Chosen({ pictures, onRemove }: { pictures: string[]; onRemove: (index: number) => void }) {
  if (!pictures.length) return null
  return (
    <ul className="chosen" aria-label="Pictures to send">
      {pictures.map((picture, index) => (
        <li key={index}>
          <img src={picture} alt={`Picture ${index + 1}`} />
          <button type="button" aria-label={`Remove picture ${index + 1}`} onClick={() => onRemove(index)}>
            ×
          </button>
        </li>
      ))}
    </ul>
  )
}
