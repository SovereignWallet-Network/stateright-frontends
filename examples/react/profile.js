import { createElement as h, useEffect, useState } from "react";

// Shows the profile of the selected user. With ignoreStale off, a slow response
// for an earlier selection overwrites the current one.
export function Profile({ load, ignoreStale }) {
  const [selected, setSelected] = useState("");
  const [shown, setShown] = useState("");
  useEffect(() => {
    if (!selected) return;
    let stale = false;
    setShown("");
    load(selected).then((name) => {
      if (!(ignoreStale && stale)) setShown(name);
    });
    return () => {
      stale = true;
    };
  }, [selected, load, ignoreStale]);
  return h(
    "div",
    null,
    ["ann", "bob"].map((name) =>
      h(
        "button",
        { key: name, id: name, onClick: () => setSelected(name) },
        name,
      ),
    ),
    h("output", { id: "selected" }, selected),
    h("output", { id: "shown" }, shown),
  );
}
