import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Text written by Claude. Images are left out, so a paper's abstract can never make the browser load one. */
export function Markdown({ children }: { children: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      disallowedElements={["img"]}
      components={{ a: ({ node, ...props }) => <a {...props} target="_blank" rel="noreferrer" className="underline hover:text-oxblood" /> }}
    >
      {children}
    </ReactMarkdown>
  );
}
