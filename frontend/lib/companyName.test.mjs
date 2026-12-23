import assert from 'node:assert/strict';
import { displayName, tidyName } from './companyName.ts';

// The names as the SEC and the B3 write them.
for (const [name, shown] of [
  ['CAVA GROUP, INC.', 'Cava Group'],
  ['DOMINION ENERGY, INC', 'Dominion Energy'],
  ['DEERE & CO', 'Deere'],
  ['MCCORMICK & CO INC', 'Mccormick'],
  ['ACME WIDGETS, CO., LTD.', 'Acme Widgets'],
  ['MARSH & MCLENNAN COMPANIES, INC.', 'Marsh & Mclennan Companies'],
  ['VISA INC.', 'Visa'],
  ['WEG S.A.', 'Weg'],
  ['Micron Technology', 'Micron Technology'],
  ['CO', 'CO'],
  ['', ''],
  [null, ''],
]) assert.equal(displayName(name), shown);

// Favorites saved before the fix keep the comma in the database.
assert.equal(tidyName('Cava Group,'), 'Cava Group');
assert.equal(tidyName('Johnson & Johnson'), 'Johnson & Johnson');
