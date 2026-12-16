// Which saved full reports belong to the asset page's ticker. Reports carry the ticker, a company name taken from the
// analysis (often "Petrobras" or "Microsoft Corporation"), or a label with the ticker in brackets, so all three are tried.

const key = (value: string) => value.normalize("NFD").replace(/[̀-ͯ]/g, "").toUpperCase().replace(/[^A-Z0-9]/g, "");

// Share classes of one company count as the same company.
const CLASSES: Record<string, string> = { GOOG: "GOOGL", BRKA: "BRKB" };

// Company names as analyses save them, by the ticker root they stand for (B3 roots drop the class digit).
const NAMES: Record<string, string> = {
  MICROSOFT: "MSFT", APPLE: "AAPL", NVIDIA: "NVDA", ALPHABET: "GOOGL", GOOGLE: "GOOGL", AMAZON: "AMZN", AMAZONCOM: "AMZN",
  META: "META", METAPLATFORMS: "META", TESLA: "TSLA", MICRON: "MU", MICRONTECHNOLOGY: "MU", SERVICENOW: "NOW",
  ADVANCEDMICRODEVICES: "AMD", BROADCOM: "AVGO", COCACOLA: "KO", BERKSHIREHATHAWAY: "BRKB", JPMORGAN: "JPM",
  JPMORGANCHASE: "JPM", JOHNSONJOHNSON: "JNJ", ELILILLY: "LLY", WALMART: "WMT", VISA: "V", MASTERCARD: "MA",
  COSTCO: "COST", ORACLE: "ORCL", EXXONMOBIL: "XOM", CHEVRON: "CVX", ABBVIE: "ABBV", BANKOFAMERICA: "BAC",
  CATERPILLAR: "CAT", LAMRESEARCH: "LRCX", NIKE: "NKE", NETFLIX: "NFLX",
  PETROBRAS: "PETR", PETROLEOBRASILEIRO: "PETR", VALE: "VALE", ITAU: "ITUB", ITAUUNIBANCO: "ITUB", BRADESCO: "BBDC",
  BANCOBRADESCO: "BBDC", BANCODOBRASIL: "BBAS", AMBEV: "ABEV", WEG: "WEGE", SANTANDER: "SANB", SANTANDERBRASIL: "SANB",
  ELETROBRAS: "ELET", SUZANO: "SUZB", GERDAU: "GGBR", BTGPACTUAL: "BPAC", LOCALIZA: "RENT", EMBRAER: "EMBR",
  ITAUSA: "ITSA", RAIADROGASIL: "RADL", TAESA: "TAEE", SABESP: "SBSP", TIMBRASIL: "TIMS", TIM: "TIMS",
  TELEFONICABRASIL: "VIVT", VIVO: "VIVT", BBSEGURIDADE: "BBSE", ENGIE: "EGIE", ENGIEBRASIL: "EGIE",
};

// Legal endings that names carry or drop: "Apple Inc.", "Vale S.A.", "Microsoft Corporation".
const ENDINGS = /(INCORPORATED|INC|CORPORATION|CORP|COMPANY|CO|HOLDINGS|HOLDING|GROUP|PLC|LTD|LIMITED|SA|NV|AG|ON|PN|UNT|NM)$/;

// The ticker root: "PETR4" and "PETR3" are one company; ".SA" and "-B" style suffixes go.
function root(ticker: string) {
  const plain = key(ticker.replace(/\.SA$/i, ""));
  const b3 = plain.match(/^([A-Z]{4})\d{1,2}$/);
  return CLASSES[plain] ?? (b3 ? b3[1] : plain);
}

function nameRoot(name: string) {
  let plain = key(name.replace(/&/g, " "));
  // Look the name up before each ending is cut, so "Costco", "Visa" and "Tesla" are not cut to other words.
  for (let i = 0; i < 4; i++) {
    if (NAMES[plain]) return root(NAMES[plain]);
    const shorter = plain.replace(ENDINGS, "");
    if (shorter === plain || shorter.length < 2) return null;
    plain = shorter;
  }
  return null;
}

export function reportMatches(symbol: string, labels: (string | null | undefined)[]) {
  const target = root(symbol);
  return labels.some(label => {
    if (!label?.trim()) return false;
    const bracket = label.match(/\(([A-Za-z0-9.\-]{1,12})\)/);
    if (bracket && root(bracket[1]) === target) return true;
    return root(label) === target || nameRoot(label.replace(/\(.*?\)/g, "")) === target;
  });
}
