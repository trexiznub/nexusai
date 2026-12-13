import remarkGfm from "remark-gfm";

// Models sometimes write <br> inside table cells. react-markdown shows raw HTML as
// literal text, so turn <br> tags into real line breaks and drop other stray tags.
const BR = /^<br\s*\/?>$/i;
const TAG = /^<\/?[a-z][^>]*>$/i;

function walk(node) {
  if (!node.children) return;
  node.children = node.children.flatMap(child => {
    if (child.type === "html") {
      if (BR.test(child.value.trim())) return [{ type: "break" }];
      if (TAG.test(child.value.trim())) return [];
    }
    walk(child);
    return [child];
  });
}

function remarkHtmlBreaks() {
  return tree => walk(tree);
}

export const mdPlugins = [remarkGfm, remarkHtmlBreaks];
