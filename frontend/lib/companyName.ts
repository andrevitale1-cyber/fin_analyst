// What is left at the end once "Inc." or "Co" is dropped: "Cava Group," or "Deere &".
const LEFTOVER = /(\s*,|\s+&)+$/;
export const tidyName = (name: string) => name.trim().replace(LEFTOVER, "");

/** A company name to show: SEC and B3 names in capitals lose the legal ending and the capitals. */
export function displayName(name: string | null | undefined) {
  const raw = tidyName(name || "");
  if (!raw || raw !== raw.toUpperCase()) return raw;
  let words = raw.split(/\s+/);
  while (words.length > 1 && /^(CORP\.?|CORPORATION|INC\.?|CO\.?|LTD\.?|PLC|S\.?A\.?|S\/A|N\.?V\.?|AG|SE)$/.test(words[words.length - 1])) words = tidyName(words.slice(0, -1).join(" ")).split(" ");
  return words.map(w => w.length <= 2 || /[.&/]/.test(w) ? w : w[0] + w.slice(1).toLowerCase()).join(" ");
}
