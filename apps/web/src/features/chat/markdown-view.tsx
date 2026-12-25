/** Adapted from Zelvara's chat-core Markdown. See apps/web/src/vendor/zelvara. */
import { TextMessagePartProvider } from "@assistant-ui/react";
import {
  MarkdownTextPrimitive,
  useIsMarkdownCodeBlock,
  type CodeHeaderProps,
} from "@assistant-ui/react-markdown";
import { CheckIcon, CopyIcon } from "lucide-react";
import { memo, useState, type ComponentProps } from "react";
import remarkGfm from "remark-gfm";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import { safeLink } from "./markdown";

// A single tilde means "about" in an answer about prices, not struck-through text.
const PLUGINS: ComponentProps<typeof MarkdownTextPrimitive>["remarkPlugins"] = [
  [remarkGfm, { singleTilde: false }],
];

/** Draws Markdown as React elements, never as HTML, so nothing in the text can run. */
export const Markdown = memo(function Markdown({
  text,
  streaming = false,
}: {
  text: string;
  streaming?: boolean;
}) {
  return (
    <TextMessagePartProvider text={text} isRunning={streaming}>
      <MarkdownTextPrimitive
        remarkPlugins={PLUGINS}
        components={COMPONENTS}
        // What has arrived is shown at once. Typing it out would hold words back.
        smooth={false}
        className="flex flex-col gap-2.5 leading-relaxed break-words"
      />
    </TextMessagePartProvider>
  );
});

interface Node {
  value?: string;
  children?: Node[];
}
const textOf = (node: Node | undefined): string =>
  node?.value ?? node?.children?.map(textOf).join("") ?? "";

function Link({ node, href }: ComponentProps<"a"> & { node?: unknown }) {
  const label = textOf(node as Node | undefined);
  const link = safeLink(label, href ?? "");
  if (!link) return <span>{label}</span>;
  return (
    <a
      href={link.url}
      target="_blank"
      rel="noopener noreferrer"
      className="text-link underline decoration-primary underline-offset-2"
    >
      <bdi>{link.label}</bdi>
      {/* The label can say anything, so show where the link really goes. */}
      {link.host && ` (${link.host})`}
    </a>
  );
}

function CodeHeader({ language, code }: CodeHeaderProps) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="-mb-2.5 flex items-center justify-between rounded-t-lg border border-b-0 bg-muted py-0.5 pr-1 pl-3 text-xs text-muted-foreground">
      <span>{language === "unknown" ? "" : language}</span>
      <Button
        size="icon-xs"
        variant="ghost"
        aria-label={copied ? "Copied" : "Copy code"}
        onBlur={() => setCopied(false)}
        onClick={() => {
          // Refused outside https. Then the picture on the button doesn't change.
          navigator.clipboard?.writeText(code.replace(/\n$/, "")).then(
            () => setCopied(true),
            () => {},
          );
        }}
      >
        {copied ? <CheckIcon aria-hidden /> : <CopyIcon aria-hidden />}
      </Button>
    </div>
  );
}

/** The properties for the element, without the parsed node that Markdown hands along. */
function own<P extends object>(props: P): Omit<P, "node"> {
  const rest: P & { node?: unknown } = { ...props };
  delete rest.node;
  return rest;
}

const heading = (size: string) =>
  function Heading(props: ComponentProps<"p">) {
    // All headings are one level here: the page has its own outline, and an answer must not break it.
    return <p {...own(props)} className={cn("font-semibold", size)} />;
  };

const COMPONENTS: ComponentProps<typeof MarkdownTextPrimitive>["components"] = {
  h1: heading("text-base"),
  h2: heading("text-base"),
  h3: heading(""),
  h4: heading(""),
  h5: heading(""),
  h6: heading(""),
  p: (props) => <p {...own(props)} className={cn("whitespace-pre-line", props.className)} />,
  a: Link,
  // A picture's address is loaded without a press, so it could carry data out. Its words do.
  img: ({ alt }) => <>{alt}</>,
  ul: (props) => (
    <ul {...own(props)} className={cn("flex list-disc flex-col gap-1 pl-5", props.className)} />
  ),
  ol: (props) => (
    <ol {...own(props)} className={cn("flex list-decimal flex-col gap-1 pl-5", props.className)} />
  ),
  blockquote: (props) => (
    <blockquote
      {...own(props)}
      className={cn("border-l-2 pl-3 text-muted-foreground", props.className)}
    />
  ),
  table: (props) => (
    <div // Scrolls, so the keyboard must be able to reach it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      role="region"
      aria-label="Table"
      className="overflow-x-auto rounded-lg border"
    >
      <table {...own(props)} className={cn("data-table", props.className)} />
    </div>
  ),
  pre: (props) => (
    <pre // Scrolls, so the keyboard must be able to reach it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      {...own(props)}
      className={cn(
        "overflow-x-auto rounded-b-lg border bg-muted/50 px-3 py-2 font-mono text-xs",
        props.className,
      )}
    />
  ),
  code: function Code(props) {
    const isBlock = useIsMarkdownCodeBlock();
    return (
      <code
        {...own(props)}
        className={cn(!isBlock && "rounded-xs bg-muted px-1 font-mono text-xs", props.className)}
      />
    );
  },
  CodeHeader,
};
