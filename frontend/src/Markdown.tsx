import { memo } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

// A click must not replace the app with a web page, and a picture from the internet would tell its
// server that the answer was read. So both are shown as text.
const components: Components = {
  a: ({ href, children }) => (
    <span className="link" title={href}>
      {children}
      {href && !String(children).includes(href) && ` (${href})`}
    </span>
  ),
  img: ({ alt, src }) => <span className="link">{`[Picture: ${alt || String(src)}]`}</span>,
}

/** What a model wrote. HTML in it is shown as text and never used. */
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {text}
      </ReactMarkdown>
    </div>
  )
})
