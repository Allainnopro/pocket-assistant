import { fireEvent, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { expect, test, vi } from "vitest"
import { SearchList, type Suggestion } from "./SearchList"

const ALL: Suggestion[] = [
  { value: "ai", label: "Artificial intelligence", group: "Tech" },
  { value: "art", label: "Art", group: "Creative" },
  { value: "dà lạt", label: "Đà Lạt" },
]
const suggest = (q: string) => ALL.filter((s) => s.label.toLowerCase().includes(q.toLowerCase().slice(0, 2)))

function setup(props: Partial<React.ComponentProps<typeof SearchList>> = {}) {
  const onPick = vi.fn()
  render(<SearchList label="Interests" disabled={false} suggest={suggest} chosen={[]} onPick={onPick} {...props} />)
  return { onPick, input: screen.getByRole("combobox", { name: "Interests" }) }
}

test("typing shows grouped suggestions; clicking picks and clears the box", async () => {
  const user = userEvent.setup()
  const { onPick, input } = setup()
  await user.type(input, "ar")
  expect(screen.getByText("Tech")).toBeInTheDocument()
  expect(screen.getByText("Creative")).toBeInTheDocument()
  await user.click(screen.getByRole("option", { name: "Art" }))
  expect(onPick).toHaveBeenCalledWith(ALL[1])
  expect(input).toHaveValue("")
})

test("ArrowDown then Enter picks the highlighted row; Enter alone picks nothing", async () => {
  const user = userEvent.setup()
  const { onPick, input } = setup({ allowFree: true })
  await user.type(input, "ar{Enter}")
  expect(onPick).not.toHaveBeenCalled()
  await user.keyboard("{ArrowDown}{Enter}")
  expect(onPick).toHaveBeenCalledWith(ALL[0])
})

test("allowFree adds a last row that picks the typed text", async () => {
  const user = userEvent.setup()
  const { onPick, input } = setup({ allowFree: true })
  await user.type(input, "Underwater basket weaving")
  const rows = screen.getAllByRole("option")
  expect(rows[rows.length - 1]).toHaveTextContent('Add "Underwater basket weaving"')
  await user.click(rows[rows.length - 1])
  expect(onPick).toHaveBeenCalledWith({ value: "Underwater basket weaving", label: "Underwater basket weaving" })
})

test("a chosen suggestion shows as chosen and cannot be picked again", async () => {
  const user = userEvent.setup()
  const { onPick, input } = setup({ chosen: ["DA LAT"] })
  await user.type(input, "đà")
  const row = screen.getByRole("option", { name: "Đà Lạt, already added" })
  expect(row).toHaveAttribute("data-chosen", "true")
  await user.click(row)
  expect(onPick).not.toHaveBeenCalled()
})

test("free text equal to a chosen value shows no Add row", async () => {
  const user = userEvent.setup()
  const { input } = setup({ allowFree: true, chosen: ["Yoga"], suggest: () => [] })
  await user.type(input, "yoga")
  expect(screen.queryByText(/Add "/)).toBeNull()
})

test("disabled disables the input", () => {
  const { input } = setup({ disabled: true })
  expect(input).toBeDisabled()
})

test("Enter during IME composition is ignored", () => {
  const { onPick, input } = setup()
  fireEvent.change(input, { target: { value: "ar" } })
  fireEvent.keyDown(input, { key: "ArrowDown" })
  fireEvent.keyDown(input, { key: "Enter", isComposing: true, keyCode: 229 })
  expect(onPick).not.toHaveBeenCalled()
})

test("arrow keys skip chosen rows", async () => {
  const user = userEvent.setup()
  const { onPick, input } = setup({ chosen: ["ai"] })
  await user.type(input, "ar")
  await user.keyboard("{ArrowDown}{Enter}")
  expect(onPick).toHaveBeenCalledWith(ALL[1])
})

test("hovering a row then Enter picks it", async () => {
  const user = userEvent.setup()
  const { onPick, input } = setup()
  await user.type(input, "ar")
  await user.hover(screen.getByRole("option", { name: "Art" }))
  await user.keyboard("{Enter}")
  expect(onPick).toHaveBeenCalledWith(ALL[1])
})
