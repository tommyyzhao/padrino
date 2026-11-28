// Scale-to-Zero Cloudflare Container wrapper hosting the packed linux-musl BAML binary.
// Sleeps at $0 whenever personal compute mesh nodes (Mac / dogian / redmi) are heartbeating.

import { Container } from '@cloudflare/containers';

export class PadrinoBamlContainer extends Container {
  defaultPort = 8080;
  sleepAfter = '2m';
  enableInternet = true;
}
