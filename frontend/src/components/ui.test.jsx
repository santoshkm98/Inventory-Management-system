import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AuthContext } from "../auth";
import { Can, Chip, Pager, Seg } from "./ui";

describe("Chip", () => {
  it("shows the word with its class", () => {
    render(<Chip cls="low" label="Low" />);
    expect(screen.getByText("Low")).toHaveClass("chip", "low");
  });
});

describe("Pager", () => {
  it("shows the range and moves between pages", async () => {
    const onPage = vi.fn();
    render(<Pager total={30} size={12} page={2} onPage={onPage} />);
    expect(screen.getByText("13–24 of 30")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Page 2" })).toHaveAttribute("aria-current", "page");
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(onPage).toHaveBeenCalledWith(3);
  });

  it("disables the ends", () => {
    render(<Pager total={5} size={12} page={1} onPage={() => {}} />);
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    expect(screen.getByText("1–5 of 5")).toBeInTheDocument();
  });

  it("shows nothing for an empty list", () => {
    const { container } = render(<Pager total={0} size={12} page={1} onPage={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("Seg", () => {
  it("marks the chosen option and reports a click", async () => {
    const onChange = vi.fn();
    render(<Seg label="Status" value="low" onChange={onChange}
                options={[["all", "All", 9], ["low", "Low", 3]]} />);
    expect(screen.getByRole("button", { name: /Low/ })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: /All/ }));
    expect(onChange).toHaveBeenCalledWith("all");
  });
});

describe("Can", () => {
  const withActions = (actions, ui) => render(
    <AuthContext.Provider value={{ can: (a) => actions.includes(a) }}>{ui}</AuthContext.Provider>);

  it("shows its children only to people allowed to do the action", () => {
    withActions(["adjust_stock"], <Can action="adjust_stock"><button>Adjust</button></Can>);
    expect(screen.getByRole("button", { name: "Adjust" })).toBeInTheDocument();
  });

  it("hides them from everyone else", () => {
    withActions(["view"], <Can action="adjust_stock"><button>Adjust</button></Can>);
    expect(screen.queryByRole("button", { name: "Adjust" })).not.toBeInTheDocument();
  });
});
