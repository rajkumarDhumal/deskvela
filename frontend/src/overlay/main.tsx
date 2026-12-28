import '@fontsource-variable/figtree/wght.css'
import { createRoot } from 'react-dom/client'
import { Overlay } from './Overlay'
import './overlay.css'

const root = document.getElementById('root')
if (!root) throw new Error('Missing #root element')
createRoot(root).render(<Overlay />)
