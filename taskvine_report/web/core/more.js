// The buttons for a small choice of a card, which stands in the address.

import {choice} from "./choice.js";
import {picked, pick} from "./state.js";

export const buttons = (label, name, titles) => choice(label, titles, () => picked(name, titles), value => pick(name, value)).node;
