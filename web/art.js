// One drawing per cuisine, in the two lead colours. Decoration only, so always aria-hidden.
const ART = {
  "South Indian":
    '<path d="M14 46 74 22c5-2 9 6 4 9L24 58c-8 4-17-8-10-12Z" fill="var(--turmeric)"/><path d="M20 50 72 27" stroke="var(--brinjal)" stroke-width="2.5" stroke-linecap="round"/><path d="M58 48h24a12 12 0 0 1-24 0Z" fill="var(--brinjal)"/><ellipse cx="70" cy="48" rx="12" ry="3" fill="var(--rice)"/>',
  "North Indian":
    '<path d="M22 34h52c4 10 1 26-14 28H36C21 60 18 44 22 34Z" fill="var(--brinjal)"/><rect x="18" y="28" width="60" height="7" rx="3.5" fill="var(--turmeric)"/><path d="M30 28c4-10 32-10 36 0Z" fill="var(--brinjal)"/><circle cx="48" cy="17" r="4" fill="var(--turmeric)"/>',
  Chinese:
    '<path d="M18 38h60c0 14-10 24-22 24H40C28 62 18 52 18 38Z" fill="var(--brinjal)"/><path d="M26 38c0-14 8-14 8 0m2 0c0-18 10-18 10 0m2 0c0-14 9-14 9 0" fill="none" stroke="var(--turmeric)" stroke-width="4" stroke-linecap="round"/><path d="m58 38 18-28m-10 28L84 14" stroke="var(--brinjal)" stroke-width="3" stroke-linecap="round"/>',
  Biryani:
    '<path d="M24 48c2-22 14-30 24-30s22 8 24 30Z" fill="var(--turmeric)"/><path d="m36 36 5-3m8-8 5 3m-8 12 6-1m8 1 4 3M34 44l4-1" stroke="var(--brinjal)" stroke-width="3" stroke-linecap="round"/><path d="M14 48h68c-3 9-12 13-20 13H34c-8 0-17-4-20-13Z" fill="var(--brinjal)"/>',
  "Street Food":
    '<path d="M22 36c0-26 52-26 52 0Z" fill="var(--turmeric)"/><rect x="18" y="38" width="60" height="9" rx="4.5" fill="var(--brinjal)"/><path d="M22 49h52c0 9-5 13-12 13H34c-7 0-12-4-12-13Z" fill="var(--turmeric)"/><path d="M36 26h.1m11-4h.1m11 5h.1" stroke="var(--brinjal)" stroke-width="4" stroke-linecap="round"/>',
  Healthy:
    '<path d="M18 40h60c0 13-10 22-22 22H40c-12 0-22-9-22-22Z" fill="var(--brinjal)"/><path d="M46 38c-14-2-18-12-16-22 12 0 20 8 16 22Z" fill="var(--turmeric)"/><path d="M50 38c0-12 8-18 20-17 0 10-8 18-20 17Z" fill="var(--turmeric)"/><path d="M34 21c4 5 8 10 11 16m22-13c-5 4-10 8-15 13" stroke="var(--brinjal)" stroke-width="2" stroke-linecap="round"/>',
  Desserts:
    '<circle cx="37" cy="32" r="12" fill="var(--turmeric)"/><circle cx="59" cy="32" r="12" fill="var(--turmeric)"/><path d="M31 27c2-3 5-4 7-4m15 4c2-3 5-4 7-4" stroke="var(--rice)" stroke-width="2.5" stroke-linecap="round" fill="none"/><path d="M18 38h60c-1 12-9 18-18 18H36c-9 0-17-6-18-18Z" fill="var(--brinjal)"/><path d="M34 62h28" stroke="var(--brinjal)" stroke-width="4" stroke-linecap="round"/>',
  Seafood:
    '<path d="M14 38c10-18 38-22 52-4l14-10c-3 8-3 20 0 28L66 42c-14 18-42 14-52-4Z" fill="var(--brinjal)"/><circle cx="28" cy="35" r="3" fill="var(--turmeric)"/><path d="M40 27c5 6 5 16 0 22m11-20c4 5 4 13 0 18" stroke="var(--turmeric)" stroke-width="3" stroke-linecap="round" fill="none"/>',
};
function art(cuisine) {
  const box = document.createElement("span");
  box.className = "art";
  box.setAttribute("aria-hidden", "true");
  // Fixed drawings from this file. No outside text reaches innerHTML.
  box.innerHTML =
    '<svg viewBox="0 0 96 72">' + (ART[cuisine] || ART.Biryani) + "</svg>";
  return box;
}
