import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../lib/api";
import { AuthContext } from "../auth";
import Login from "./Login";

function setup({ signIn = vi.fn().mockResolvedValue({}), demoPassword = "demo-pass-123" } = {}) {
  render(
    <AuthContext.Provider value={{ user: null, signIn }}>
      <MemoryRouter><Login demoPassword={demoPassword} /></MemoryRouter>
    </AuthContext.Provider>,
  );
  return { signIn, user: userEvent.setup() };
}

const ROLES = [
  ["Store Manager", "Alex Morgan", "alex.morgan@example.test"],
  ["Procurement", "Sam Rivera", "sam.rivera@example.test"],
  ["Purchase Manager", "Morgan Ellis", "morgan.ellis@example.test"],
  ["Production", "Jamie Lee", "jamie.lee@example.test"],
  ["Admin", "Casey Brooks", "casey.brooks@example.test"],
  ["Viewer", "Riley Chen", "riley.chen@example.test"],
];

describe("the sign-in page", () => {
  it("shows every demo role with its person", () => {
    setup();
    for (const [role, person] of ROLES) {
      expect(screen.getByRole("button", { name: new RegExp(`${role}.*${person}`, "i") }))
        .toBeInTheDocument();
    }
  });

  it.each(ROLES)("clicking %s fills the email and password", async (role, person, email) => {
    const { user } = setup();
    await user.click(screen.getByRole("button", { name: new RegExp(`${role}.*${person}`, "i") }));
    expect(screen.getByLabelText("Email")).toHaveValue(email);
    expect(screen.getByLabelText("Password")).toHaveValue("demo-pass-123");
  });

  it("marks the chosen role", async () => {
    const { user } = setup();
    const card = screen.getByRole("button", { name: /Procurement.*Sam Rivera/i });
    expect(card).toHaveAttribute("aria-pressed", "false");
    await user.click(card);
    expect(card).toHaveAttribute("aria-pressed", "true");
  });

  it("fills only the email and moves to the password when no demo password is set", async () => {
    const { user } = setup({ demoPassword: null });
    await user.click(screen.getByRole("button", { name: /Admin.*Casey Brooks/i }));
    expect(screen.getByLabelText("Email")).toHaveValue("casey.brooks@example.test");
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(screen.getByLabelText("Password")).toHaveFocus();
  });

  it("signs in with what is in the form", async () => {
    const { signIn, user } = setup();
    await user.click(screen.getByRole("button", { name: /Production.*Jamie Lee/i }));
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(signIn).toHaveBeenCalledWith(
      "jamie.lee@example.test", "demo-pass-123"));
  });

  it("shows the server's message when the sign-in is refused", async () => {
    const signIn = vi.fn().mockRejectedValue(new ApiError(401, "Invalid email or password."));
    const { user } = setup({ signIn });
    await user.click(screen.getByRole("button", { name: /Viewer.*Riley Chen/i }));
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password.");
  });

  it("asks for both fields before calling the server", async () => {
    const { signIn, user } = setup();
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(signIn).not.toHaveBeenCalled();
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter your email and password.");
  });
});
