import assert from 'node:assert/strict';
import { flagOf } from './countryFlag.ts';

for (const [name, country] of [['Brasil', 'BR'], ['Brazil', 'BR'], ['Estados Unidos', 'US'], ['United States', 'US'], ['United States of America', 'US'],
  ['República Popular da China', 'CN'], ["People's Republic of China", 'CN'], ['Taiwan', 'TW'], ['República da China', 'TW'], ['Países Baixos', 'NL'],
  ['República da Irlanda', 'IE'], ['Ireland', 'IE'], ['Suíça', 'CH']]) assert.equal(flagOf(name), country, name);
// A country without a drawing keeps the globe, and a name that only contains another doesn't borrow its flag.
for (const name of ['Bermudas', 'Irlanda do Norte', 'Northern Ireland', 'Estados Unidos Mexicanos', '']) assert.equal(flagOf(name), null, name);
