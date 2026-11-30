import { render, screen } from "@testing-library/react"
import { expect, test } from "vitest"
import { Pills, ToggleButton } from "./Pills"

const OPTIONS = [{ value: "a", label: "Alpha" }, { value: "b", label: "Beta" }]
const state = (name: string) => {
  const b = screen.getByRole("button", { name })
  return [b.getAttribute("data-selected"), b.getAttribute("aria-pressed")]
}

test("a selected pill is marked, and stays marked when disabled", () => {
  render(<Pills options={OPTIONS} value="a" disabled onChange={() => {}} />)
  expect(state("Alpha")).toEqual(["true", "true"])
  expect(state("Beta")).toEqual(["false", "false"])
  expect(screen.getByRole("button", { name: "Alpha" })).toBeDisabled()
})

test("a selected toggle is marked, and stays marked when disabled", () => {
  render(<ToggleButton selected disabled onClick={() => {}}>Skip</ToggleButton>)
  expect(state("Skip")).toEqual(["true", "true"])
})
