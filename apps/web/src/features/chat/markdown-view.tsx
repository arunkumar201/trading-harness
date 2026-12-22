import { memo, type ReactNode } from "react";

import { cn } from "@/lib/utils";

import { parseMarkdown, type Block, type Inline } from "./markdown";

/** Draws Markdown as React elements, never as HTML, so nothing in the text can run. */
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  return (
    <div className="flex flex-col gap-2 break-words">
      {parseMarkdown(text).map((block) => (
        <BlockView key={block.at} block={block} />
      ))}
    </div>
  );
});

function BlockView({ block }: { block: Block }) {
  switch (block.type) {
    case "paragraph":
      return <p className="whitespace-pre-line">{renderInline(block.children)}</p>;
    case "heading":
      return <p className="font-semibold">{renderInline(block.children)}</p>;
    case "code":
      return (
        <pre // Scrolls, so the keyboard must be able to reach it.
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          className="overflow-x-auto border bg-muted px-2 py-1.5 font-mono text-xs"
        >
          <code>{block.text}</code>
        </pre>
      );
    case "list": {
      const List = block.ordered ? "ol" : "ul";
      return (
        <List
          start={block.ordered ? block.start : undefined}
          className={cn("flex flex-col gap-1 pl-5", block.ordered ? "list-decimal" : "list-disc")}
        >
          {block.items.map((item) => (
            <li
              key={item.at}
              className={cn(item.depth > 0 && "list-[circle]")}
              style={{ marginLeft: `${item.depth}rem` }}
            >
              {renderInline(item.children)}
            </li>
          ))}
        </List>
      );
    }
    case "table":
      return (
        <div // Scrolls, so the keyboard must be able to reach it.
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          role="region"
          aria-label="Table"
          className="overflow-x-auto border"
        >
          <table className="data-table">
            <thead>
              <tr>
                {block.head.map((cell) => (
                  <th key={cell.at} scope="col">
                    {renderInline(cell.children)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row) => (
                <tr key={row.at}>
                  {row.cells.map((cell) => (
                    <td key={cell.at}>{renderInline(cell.children)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
  }
}

/** Characters that reorder the text around them, which could turn the host backwards. */
const DIRECTION_MARKS = /[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g;

/** True only when the label is the address itself, so there is nothing more to say. */
const isAddress = (label: string, url: string): boolean => label === url || `${label}/` === url;

function renderInline(parts: readonly Inline[]): ReactNode {
  return parts.map((part) => {
    switch (part.type) {
      case "text":
        return <span key={part.at}>{part.text}</span>;
      case "code":
        return (
          <code key={part.at} className="rounded-xs bg-muted px-1 font-mono text-xs">
            {part.text}
          </code>
        );
      case "bold":
        return (
          <strong key={part.at} className="font-semibold">
            {renderInline(part.children)}
          </strong>
        );
      case "link":
        return (
          <a
            key={part.at}
            href={part.url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-primary underline underline-offset-2"
          >
            <bdi>{part.text.replace(DIRECTION_MARKS, "")}</bdi>
            {/* The label can say anything, so show where the link really goes. */}
            {!isAddress(part.text, part.url) && ` (${part.host})`}
          </a>
        );
    }
  });
}
