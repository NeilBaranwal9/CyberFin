# Hyperframes Composition Brief: CyberFin V2.1

## Objective
Create a short, institutional launch/explainer brag video for **CyberFin V2.1 — Obsidian Intelligence Terminal** for embedding in `README.md` so engineers, analysts, and reviewers immediately grasp the 4-layer detection workflow.

## Output
- Composition directory: `brag-output/composition/`
- Rendered video: `brag-output/brag.mp4`
- Format: landscape — `1920x1080`, 30fps
- Duration: `24` seconds

## Source Material
- Project root: `c:\Users\Neil baranwal\OneDrive\Desktop\projects\Cyberfin`
- Primary files read: `README.md`, `cyberfin/ui/theme.py`, `.streamlit/config.toml`, `brag-output/brag-plan.md`
- Product name: `CyberFin V2.1`
- Tagline / strongest claim: `Fraud moves in milliseconds. So does the signal.`
- Key UI moments to recreate (using placeholder IDs only):
  1. `Live Operations` segmented KPI ribbon + detection stream + docked `Adversarial Injector` (`RAT Account Takeover`)
  2. `Entity 360` 4-layer score fusion arc gauge + decoupled top-6 SHAP waterfall + interleaved cyber-financial timeline
  3. `Network Graph` heterogeneous entity graph with crimson 4-hop circular wash loop & Louvain ring dossier
  4. `FIU-IND FINnet 2.0 STR PDF` compliance dossier card
- Copy that must appear verbatim:
  - `Fraud moves in milliseconds.`
  - `So does the signal.`
  - `CYBERFIN V2.1`
  - `Obsidian Intelligence Terminal`
  - `FIU-IND FINnet 2.0 STR`

## Creative Direction
- Tone preset: `polished`
- Creative direction: institutional financial-crime terminal film (Palantir Gotham x Stripe Radar x Linear x Bloomberg Terminal)
- Interpretation: Calm, precise, hairline-bordered dark carbon surfaces; crisp tabular numerals; zero emojis; zero neon glow or purple/cyan gradients; surgical semantic accents (`#E5484D`, `#F5A524`, `#30A46C`); human-readable domain labels (zero raw snake_case); restrained easing with purposeful holds so every metric is legible.
- Hook: `"Fraud moves in milliseconds. So does the signal."` + geometric brand mark reveal.
- Outro / punchline: `CYBERFIN V2.1` / `Obsidian Intelligence Terminal` + synthetic benchmark disclosure (`--seed 42`).
- Avoid:
  - Generic SaaS language or hype
  - Emojis, raw snake_case variable names, or decorative neon glows
  - Unrelated visual redesign (stay faithful to CyberFin's exact Obsidian palette)
  - Real database rows or secrets (use `ACC_DEMO_*`, `CASE_DEMO_*`, `RING_DEMO_*`, `203.0.113.14`)

## Visual Identity
- Background: `#09090B`
- Panel Surface: `#111114`
- Elevated Surface: `#18181B`
- Hairline Border: `rgba(255, 255, 255, 0.10)`
- Text Primary: `#F4F4F5`
- Text Secondary: `#A1A1AA` (WCAG AA compliant on `#09090B` and `#111114`)
- Critical / Risk-Increasing: `#E5484D` (readable text tint `#F87171` on dark fills)
- Warning / Hold: `#F5A524`
- Healthy / Allow / Mitigating: `#30A46C` (readable text tint `#4ADE80` / `#52C78E` on dark fills)
- Display font: `Inter` (local bundled `.woff2`/`.ttf` with `@font-face`)
- Mono font: `JetBrains Mono` (local bundled `.woff2`/`.ttf` with `@font-face`)
- Brand emblem SVG: exact path from `cyberfin/ui/theme.py` (`polygon` cube + center edges).

## Storyboard
1. **Hook & Brand Reveal** — `3.4s` — Headline + geometric emblem + `CYBERFIN V2.1 — Obsidian Intelligence Terminal`
2. **Live Operations & Adversarial Injector** — `5.2s` — 6-metric KPI strip + detection stream + animated click on `RAT Account Takeover` -> capture card (`78.62` risk, `CASE_DEMO_108`)
3. **Entity 360 & Decoupled SHAP** — `4.4s` — Subject strip + arc gauge (`78.6`) + 4-layer bars + top-6 SHAP waterfall + interleaved cyber-financial timeline
4. **Network Graph & Wash Loops** — `4.4s` — Heterogeneous entity graph (`ACCOUNT`, `DEVICE`, `IP`) + animated 4-hop wash loop + Louvain ring dossier (`5` rings, `3` loops, `1.84% -> 1.32%` Hard-Neg FPR)
5. **FIU-IND STR PDF & Outro** — `6.65s` — 7-section FINnet 2.0 STR PDF card (`55.98 ms`, `9,035 bytes`) + `120` tests / `0` audit issues / `Repowise 9.46/10` -> clean closing `CYBERFIN V2.1` lockup at `20.19s` (`672.8 TPS E2E`)

## Audio
- Audio role: sparse professional accents over a clean steady bed
- Audio arc: restrained entrance -> subtle click on simulated injection -> soft reveal hits on Entity 360 / Network Graph -> clean bell ring & fade out over closing lockup
- Music: `happy-beats-business-moves-vol-12-by-ende-dot-app.mp3` (109.96 BPM, trimmed/faded inside 22s)
- Music treatment: start gently (~0.18 volume, 0.8s fade-in), smooth presence through product scenes (~0.24), duck down gently from `18.6s` to `0.0` at `22.0s` so the bell rings cleanly.
- Music cue guidance: `C:\Users\Neil baranwal\.gemini\config\skills\brag\assets\music\cues\happy-beats-business-moves-vol-12-by-ende-dot-app.music-cues.md`
  - Strong cues locked: `8.74s` (Entity 360), `13.11s` (Network Graph), `17.47s` (FIU-IND STR) + `18.56s` (outro lockup bell)
- Audio-reactive treatment: none (clean deterministic precision suits institutional AML; subtle CSS grid stillness keeps contrast crisp)
- Selected SFX (copied locally into `assets/sfx/`):
  - `impactSoft_medium_001.ogg` (low HF risk) — major scene transitions
  - `interface/click_002.ogg` (low HF risk) — simulated `Run` click on `RAT Account Takeover`
  - `casino/card-slide-1.ogg` (medium HF risk) — isolated card reveal for capture/STR card
  - `impact/impactBell_heavy_000.ogg` (medium HF risk) — final logo payoff at `18.56s`
- Audio files: stored under `brag-output/composition/assets/music/` and `brag-output/composition/assets/sfx/`.

## Hyperframes Requirements
- Standalone root `<div data-composition-id="cyberfin-brag" data-width="1920" data-height="1080" data-duration="22">` directly in `<body>`.
- Local `@font-face` declarations for `Inter` and `JetBrains Mono` plus local `assets/vendor/gsap.min.js`.
- Only sRGB hex/rgb/rgba colors (zero `oklch()`).
- Unique `id` on every `<audio>` element, ascending `data-track-index` for overlapping clips, no `crossorigin`.
- Single paused GSAP timeline registered at `window.__timelines["cyberfin-brag"]` after build completes.
- Never tween CSS-transformed properties without `gsap.fromTo`; never animate `display`/`visibility`/`autoAlpha` on `.clip` elements.
- `npx hyperframes check` must pass with 0 errors and non-zero WCAG contrast checks before rendering.
