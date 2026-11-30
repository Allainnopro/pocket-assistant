// The profile form's pill values (spec 2026-11-28-profile-form-design.md).
export const BOOST = [5, 15, 30]
export const PENALTY = [-5, -15, -30]
export const OUTSIDE_HOME = [0, -30, -100]
export const LEVEL_LABELS = ["a little", "some", "a lot"]

/** The option closest to `value`; a tie goes to the larger magnitude (10 -> 15, -20 -> -30). */
export function nearest(value: number, options: number[]): number {
  return options.reduce((best, option) => {
    const gap = Math.abs(option - value) - Math.abs(best - value)
    return gap < 0 || (gap === 0 && Math.abs(option) > Math.abs(best)) ? option : best
  })
}
