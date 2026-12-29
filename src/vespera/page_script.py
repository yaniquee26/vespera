"""The small script Vespera puts in a page it opened: it notes how a person sent a message, and
reads the visible text. It changes nothing on the page and sends nothing anywhere.

A place is written as a CSS selector and, if needed, a walk through child elements ("#chat /1/0");
" >> " goes into a shadow root.
"""

SCRIPT = r"""
(() => {
  if (window.__chatPage) return;
  const attributes = ["id", "data-testid", "name", "aria-label", "placeholder"];
  const typed = new Set(["text", "search", ""]);
  let kept = [];

  const isField = (el) => el instanceof HTMLElement && (el.isContentEditable
    || el.localName === "textarea"
    || (el.localName === "input" && typed.has((el.getAttribute("type") || "").toLowerCase())));
  const fieldOf = (el) => {           // the whole editor, not a paragraph in it
    while (el.isContentEditable && el.parentElement && el.parentElement.isContentEditable)
      el = el.parentElement;
    return el;
  };
  const value = (el) => el.isContentEditable ? el.innerText : el.value;

  const named = (el, root) => {
    for (const name of attributes) {
      const text = el.getAttribute(name);
      if (!text || text.length > 80 || (name === "id" && /\d{3}|:/.test(text))) continue;
      const selector = name === "id" ? "#" + CSS.escape(text)
        : `${el.localName}[${name}=${JSON.stringify(text)}]`;
      if (root.querySelectorAll(selector).length === 1) return selector;
    }
    return null;
  };
  const place = (el) => {
    const root = el.getRootNode();
    const walk = [];
    let start = el, selector = named(el, root);
    while (!selector && start.parentElement) {
      walk.unshift([...start.parentElement.children].indexOf(start));
      start = start.parentElement;
      selector = named(start, root);
    }
    if (!selector && root instanceof ShadowRoot) {
      walk.unshift([...root.children].indexOf(start));
      selector = "";
    }
    const here = (selector ?? "html") + (walk.length ? " /" + walk.join("/") : "");
    return root instanceof ShadowRoot ? place(root.host) + " >> " + here : here;
  };
  const find = (path) => {
    let root = document, el = null;
    for (const step of path.split(" >> ")) {
      if (el) root = el.shadowRoot;
      if (!root) return null;
      const [, selector, walk] = step.match(/^(.*?)(?: ?\/([\d/]+))?$/);
      el = selector ? root.querySelector(selector) : root;
      for (const index of walk ? walk.split("/") : []) el = el && el.children[Number(index)];
      if (!el) return null;
    }
    return el;
  };

  const skipped = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "TEXTAREA", "INPUT",
                           "SELECT", "BUTTON", "IFRAME", "HEAD"]);
  const web = (url) => /^https?:/i.test(url || "");
  const blocks = (path) => {
    const region = path ? find(path) : null;
    const found = [];
    let owner = null;
    const add = (text, block, inside) => {
      if (owner !== block) { found.push({text: "", el: block, inside}); owner = block; }
      found[found.length - 1].text += text;
    };
    const walk = (node, block, inside) => {
      if (node.nodeType === Node.TEXT_NODE) {
        if (node.data.trim()) add(node.data.replace(/\s+/g, " "), block, inside);
        else if (owner === block && node.data) add(" ", block, inside);
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE || skipped.has(node.tagName)
          || (node.isContentEditable && isField(node))) return;
      const style = getComputedStyle(node);
      if (style.display === "none" || style.visibility === "hidden") return;
      if (node === region) inside = true;
      if (node.tagName === "BR") { if (owner === block) add("\n", block, inside); return; }
      if (node.tagName === "IMG") {
        if (web(node.src)) add(`![${node.alt}](${node.src})`, block, inside);
        return;
      }
      const own = !/^inline|^contents$/.test(style.display);
      const target = own ? node : block;
      if (own) owner = null;
      const link = node.tagName === "A" && web(node.href)
        && node.textContent.trim() !== node.href ? node.href : null;
      if (link) add("[", target, inside);
      const inner = node.shadowRoot ? node.shadowRoot.childNodes
        : node.tagName === "SLOT" && node.assignedNodes().length ? node.assignedNodes()
        : node.childNodes;
      for (const child of inner) walk(child, target, inside);
      if (link) add(`](${link})`, target, inside);
      if (own) owner = null;
    };
    if (document.body) walk(document.body, document.body, !region);
    const shown = found.map((item) => ({...item, text: item.text.trim()}))
      .filter((item) => item.text);
    kept = shown.map((item) => item.el);
    return shown.map((item) => [item.text, item.inside]);
  };
  const region = ([first, second]) => {   // the smallest element with both blocks in it
    const above = [];
    for (let el = kept[first]; el; el = el.parentNode || el.host) above.push(el);
    for (let el = kept[second]; el; el = el.parentNode || el.host)
      if (above.includes(el))
        return el instanceof Element && el !== document.body && el !== document.documentElement
          ? place(el) : "";
    return "";
  };

  let field = null, box = "";
  const note = (send) => {
    if (!field || !field.isConnected || !value(field).trim()) return;
    const text = value(field);
    window.__chatSent?.({field: box, send, question: text, opened: performance.timeOrigin,
                       before: blocks("").map((b) => b[0])});
  };
  const target = (event) => event.composedPath()[0];
  document.addEventListener("input", (event) => {
    const el = target(event);
    if (el instanceof Element && isField(el)) { field = fieldOf(el); box = place(field); }
  }, true);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing && field
        && event.composedPath().includes(field)) note("enter");
  }, true);
  document.addEventListener("click", (event) => {
    const path = event.composedPath().filter((el) => el instanceof Element);
    if (!event.isTrusted || !path.length || (field && path.includes(field))) return;
    const pressed = path.find((el) => el.matches("button, a, input, [role=button]")) || path[0];
    if (field) note(place(pressed));
    else if (!isField(pressed)) window.__chatClick?.(place(pressed));
  }, true);

  Object.defineProperty(window, "__chatPage", {value: {blocks, find, place, region, value}});
})()
"""

BLOCKS = "(region) => window.__chatPage.blocks(region)"
FIND = "(path) => window.__chatPage.find(path)"
REGION = "(pair) => window.__chatPage.region(pair)"
VALUE = "(el) => window.__chatPage.value(el)"
PLACE = "(el) => window.__chatPage.place(el)"
OPENED = "() => performance.timeOrigin"  # tells one opened page from the next
