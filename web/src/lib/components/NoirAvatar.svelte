<script lang="ts" module>
  import type { Hat, Prop } from '$lib/theater/personas';

  const ell = (cx: number, cy: number, rx: number, ry: number): string =>
    `M${cx - rx} ${cy}a${rx} ${ry} 0 1 0 ${rx * 2} 0a${rx} ${ry} 0 1 0 ${-rx * 2} 0Z`;

  // One <path> per subpath: overlapping subpaths with opposite winding would punch holes.
  const parts = (d: string): string[] => d.split(/(?=M)/);

  const BUST = `${ell(50, 54, 17, 20)}M43 68h14v16H43ZM6 120C6 96 24 87 42 82h16c18 5 36 14 36 38Z`;

  // d = silhouette shape, t = optional tilt, shade = cast a brim shadow over the eyes.
  const HAT: Record<Hat, { d: string; t?: string; shade?: boolean }> = {
    fedora: { d: `${ell(50, 38, 31, 5.5)}M31 38C29 21 36 12 44 14q6 5 12 0c8-2 15 7 13 24Z`, shade: true },
    trilby: {
      d: `${ell(50, 38, 24, 4)}M33 38c0-13 5-19 17-19s17 6 17 19Z`,
      t: 'rotate(-9 50 38)',
      shade: true
    },
    bowler: { d: `${ell(50, 38, 27, 4.2)}M32 38C32 14 68 14 68 38Z`, shade: true },
    flatcap: { d: 'M27 41C26 26 40 19 54 20c14 1 22 9 24 17l11 4c-7 4-17 3-26 1H27Z' },
    tophat: { d: `${ell(50, 38, 28, 4.6)}M35 38 33 3h34l-2 35Z`, shade: true },
    cloche: { d: 'M27 54C24 28 37 15 50 15s26 13 23 39c-5-7-14-10-23-10s-18 3-23 10Z' },
    beret: { d: 'M26 37C22 22 44 13 59 16c16 3 22 16 13 22-11 5-35 5-46-1ZM50 10h4v7h-4Z' },
    widebrim: { d: `${ell(50, 39, 43, 6)}M34 39c0-16 6-22 16-22s16 6 16 22Z`, shade: true },
    visor: { d: 'M32 44c-2-8 4-13 18-13s20 5 18 13l15 9Q50 43 17 53Z' },
    homburg: { d: `${ell(50, 38, 28, 5)}M33 38C30 18 38 9 50 15c12-6 20 3 17 23Z`, shade: true },
    boater: { d: `${ell(50, 38, 33, 4)}M34 38V21h32v17Z`, shade: true },
    peaked: { d: 'M30 39 26 22c13-10 35-10 48 0l-4 17ZM31 38h38l5 9Q50 40 26 47Z', shade: true }
  };

  // add = joins the silhouette, smoke = stroked into the silhouette, over = drawn on top in paper.
  const PROP: Record<Prop, { add?: string; smoke?: string; over?: string }> = {
    none: {},
    cigarette: { add: 'M55 63.5 79 59.5l.6 3L55.6 66.5Z', smoke: 'M81 57c4-6-4-9 0-15s-3-9 1-14' },
    cigar: { add: 'M55 62 76 59q4 2 1 6L56 68Z', smoke: 'M80 56c5-6-4-10 1-17' },
    pipe: { add: 'M55 63l14 4v-6h13v11c0 7-12 7-14 1l-13-5Z', smoke: 'M76 56c4-5-3-8 1-14' },
    glasses: { over: `${ell(42, 53, 6.5, 6)}${ell(58, 53, 6.5, 6)}M47 51h6v2.4h-6Z` },
    monocle: { over: `${ell(58, 53, 7, 7)}M63 59l5 24-1.6.4-5-24Z` },
    scarf: { over: 'M40 72h20l3 10-10 3 3 26H45l1-26-9-3Z' },
    bowtie: { over: 'M50 86 38 79v14ZM50 86l12-7v14ZM47.5 83.5h5v5h-5Z' },
    collar: { add: 'M24 92 39 58l9 26ZM76 92 61 58l-9 26Z' }
  };
</script>

<script lang="ts">
  import { labLogoUrl } from '$lib/api';
  import { personaColor, type Persona } from '$lib/theater/personas';

  interface Props {
    persona: Persona;
    lab: string;
    size?: number;
    dead?: boolean;
    speaking?: boolean;
    mirror?: boolean;
  }

  let { persona, lab, size = 56, dead = false, speaking = false, mirror = false }: Props = $props();

  const uid = $props.id();
  const color = $derived(personaColor(persona, lab));
  const logo = $derived(persona.logo || labLogoUrl(lab));
  const hat = $derived(HAT[persona.hat]);
  const prop = $derived(PROP[persona.prop]);
</script>

<svg
  viewBox="0 0 100 120"
  width={size}
  height={size * 1.2}
  aria-hidden="true"
  class="noir-avatar"
  class:dead
  class:speaking
  style="--glow: {color || '#ecd58a'}"
>
  <defs>
    <mask id="{uid}-m" maskUnits="userSpaceOnUse" x="0" y="0" width="100" height="120">
      <g fill="#fff" transform={mirror ? 'translate(100 0) scale(-1 1)' : undefined}>
        {#each parts(BUST) as d}<path {d} />{/each}
        {#each parts(hat.d) as d}<path {d} transform={hat.t} />{/each}
        {#if prop.add}{#each parts(prop.add) as d}<path {d} />{/each}{/if}
        {#if prop.smoke}
          <path d={prop.smoke} fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" opacity="0.7" />
        {/if}
      </g>
    </mask>
    {#if logo && color}
      <!-- Two marks per tile in a brick layout; the extra copies wrap marks across tile edges. -->
      <pattern id="{uid}-p" patternUnits="userSpaceOnUse" width="34" height="34" patternTransform="rotate(-18)">
        {#each [[2, 2], [19, 19], [-15, 19], [19, -15], [-15, -15]] as [x, y]}
          <image href={logo} {x} {y} width="21" height="21" />
        {/each}
      </pattern>
      <!-- Flatten any logo artwork (colour or currentColor) to one paper tone, keep its alpha. -->
      <filter id="{uid}-f" color-interpolation-filters="sRGB">
        <feColorMatrix values="0 0 0 0 0.96  0 0 0 0 0.94  0 0 0 0 0.89  0 0 0 0.92 0" />
      </filter>
    {/if}
  </defs>
  <g mask="url(#{uid}-m)">
    <rect width="100" height="120" fill={color || '#d9d5c9'} />
    {#if logo && color}
      <rect width="100" height="120" fill="rgba(21,20,15,0.34)" />
      <rect width="100" height="120" fill="url(#{uid}-p)" filter="url(#{uid}-f)" />
    {/if}
    {#if hat.shade}<rect y="40" width="100" height="9" fill="rgba(21,20,15,0.5)" />{/if}
  </g>
  {#if prop.over}
    <path
      d={prop.over}
      fill="#f1efe6"
      stroke="#15140f"
      stroke-width="1.2"
      transform={mirror ? 'translate(100 0) scale(-1 1)' : undefined}
    />
  {/if}
</svg>

<style>
  .noir-avatar {
    display: block;
    overflow: visible;
    transform-origin: 50% 100%;
    filter: drop-shadow(0 3px 5px rgba(0, 0, 0, 0.6));
    transition:
      filter 0.25s ease,
      opacity 0.25s ease,
      transform 0.25s ease;
  }
  .noir-avatar.speaking {
    filter: drop-shadow(0 0 9px var(--glow)) drop-shadow(0 0 2px var(--glow));
    transform: scale(1.12);
  }
  .noir-avatar.dead {
    filter: grayscale(1) brightness(0.55);
    opacity: 0.55;
  }
  @media (prefers-reduced-motion: reduce) {
    .noir-avatar {
      transition: none;
    }
  }
</style>
