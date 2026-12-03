import { Fragment, type ReactNode } from 'react';
import { parseMarkdown, type Inline } from './markdown-parse';

interface MarkdownProps {
  text: string;
  /** True while the text is still arriving, so a half-typed [cN] marker is hidden. */
  streaming?: boolean;
  /** Renders a [cN] source marker; without it the marker stays as plain text. */
  renderCite?: (label: string) => ReactNode;
}

const heading = 'm-0 mt-3 mb-1 font-semibold first:mt-0';
const code = 'rounded bg-sunken px-1 py-px font-mono text-[0.88em]';

/** Safe markdown: every piece of text goes through React, never through innerHTML. */
export function Markdown({ text, streaming = false, renderCite }: MarkdownProps) {
  const inline = (nodes: Inline[]): ReactNode =>
    nodes.map((node, i) => {
      switch (node.type) {
        case 'bold':
          return <strong key={i}>{node.text}</strong>;
        case 'code':
          return (
            <code key={i} className={code}>
              {node.text}
            </code>
          );
        case 'cite':
          return (
            <Fragment key={i}>{renderCite ? renderCite(node.label) : `[${node.label}]`}</Fragment>
          );
        default:
          return <Fragment key={i}>{node.text}</Fragment>;
      }
    });

  return (
    <div className="flex flex-col gap-2">
      {parseMarkdown(text, streaming).map((block, i) => {
        if (block.type === 'heading') {
          return block.level <= 2 ? (
            <h3 key={i} className={`${heading} text-[1.02rem]`}>
              {inline(block.inline)}
            </h3>
          ) : (
            <h4 key={i} className={`${heading} text-[0.95rem]`}>
              {inline(block.inline)}
            </h4>
          );
        }
        if (block.type === 'list') {
          const List = block.ordered ? 'ol' : 'ul';
          return (
            <List
              key={i}
              className={`m-0 flex flex-col gap-1 pl-5 ${block.ordered ? 'list-decimal' : 'list-disc'}`}
            >
              {block.items.map((item, j) => (
                <li key={j}>{inline(item)}</li>
              ))}
            </List>
          );
        }
        return (
          <p key={i} className="m-0">
            {inline(block.inline)}
          </p>
        );
      })}
    </div>
  );
}
