// The browser loads d3 as a global from a CDN; tests use the same major from npm.
import * as d3 from 'd3';

globalThis.d3 = d3;
