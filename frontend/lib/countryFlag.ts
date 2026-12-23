// The countries with a drawn flag, by the names Wikidata gives them in Portuguese and in English.
const NAMES = {
  TW: "taiwan|república da china|republic of china", CN: "(república popular da )?china|people's republic of china",
  BR: "brasil|brazil", US: "estados unidos( da américa)?|united states( of america)?", CA: "canadá|canada",
  GB: "reino unido|united kingdom", IE: "(república da )?irlanda|(republic of )?ireland", CH: "suíça|switzerland",
  NL: "(reino dos )?países baixos|holanda|(kingdom of the )?netherlands", LU: "luxemburgo|luxembourg", DE: "alemanha|germany",
  FR: "frança|france", JP: "japão|japan", IL: "israel",
};
export type Country = keyof typeof NAMES;

/** The country a name stands for, or null when there is no flag for it. */
export const flagOf = (name: string): Country | null =>
  (Object.keys(NAMES) as Country[]).find(c => new RegExp(`^(${NAMES[c]})$`, "i").test(name.trim())) ?? null;
