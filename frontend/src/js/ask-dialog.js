/**
 * A short question with a few buttons, used where an action needs a choice
 * first; ``items`` lists what it is about (v2.46). Resolves to the id of the chosen button, or null for Batal / Esc.
 */

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function askChoice({ title: heading, text, items = [], note = "", choices }) {
  return new Promise((resolve) => {
    const dialog = element("dialog", "split-dialog drop-dialog");
    const body = element("div", "split-dialog-form");
    const title = element("h3", null, heading);
    title.id = "ask-dialog-title";
    dialog.setAttribute("aria-labelledby", title.id);
    const actions = element("div", "split-dialog-actions");
    const cancel = element("button", "button button-small", "Batal");
    cancel.type = "button";
    let answer = null;
    const pick = (id) => { answer = id; dialog.close(); };
    cancel.addEventListener("click", () => pick(null));
    actions.append(cancel);
    // The suggested choice stands last, at the right, like in other dialogs.
    [...choices].reverse().forEach((choice, index, list) => {
      const suggested = index === list.length - 1;
      const button = element("button", `button button-small${suggested ? " button-primary" : ""}`, choice.label);
      button.type = "button";
      button.title = choice.label;
      if (suggested) button.autofocus = true;
      button.addEventListener("click", () => pick(choice.id));
      actions.append(button);
    });
    body.append(title, element("p", "drop-dialog-text", text));
    if (items.length) {
      const list = element("ul", "ask-dialog-list");
      items.forEach((item) => list.append(element("li", null, item)));
      body.append(list);
    }
    if (note) body.append(element("p", "split-dialog-note", note));
    body.append(actions);
    dialog.append(body);
    dialog.addEventListener("click", (event) => { if (event.target === dialog) pick(null); });
    dialog.addEventListener("close", () => { dialog.remove(); resolve(answer); });
    document.body.append(dialog);
    dialog.showModal();
  });
}
