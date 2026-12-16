// Feedback on the sample data: sent from any page with that page's address, then answered on the Feedback
// page (in the demo the signed-in person is also support). Invented text only.
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderApp } from "@/test/utils";

describe("feedback", () => {
  it("is sent from any page, and answered on the Feedback page", async () => {
    const user = userEvent.setup();
    const router = renderApp("/payments");

    await user.click(await screen.findByRole("button", { name: "Report a problem" }));
    const dialog = screen.getByRole("dialog", { name: "Send feedback" });
    await user.click(within(dialog).getByText("Suggestion"));
    await user.type(within(dialog).getByLabelText("What happened, or what would help?"), "Show the total of the month");
    await user.click(within(dialog).getByRole("button", { name: "Send" }));
    expect(await within(dialog).findByText("Thank you. The answer will appear on the Feedback page.")).toBeInTheDocument();

    await user.click(within(dialog).getByRole("link", { name: "Feedback" }));
    expect(router.state.location.pathname).toBe("/feedback");
    const item = await screen.findByRole("article", { name: /Suggestion/ });
    expect(within(item).getByText("Show the total of the month")).toBeInTheDocument();
    expect(within(item).getByText("/payments")).toBeInTheDocument();
    expect(within(item).getByLabelText("Status")).toHaveValue("new");

    await user.type(within(item).getByPlaceholderText("Write a reply"), "Added in the next version");
    await user.click(within(item).getByRole("button", { name: "Reply" }));
    expect(await within(item).findByText("Added in the next version")).toBeInTheDocument();

    await user.selectOptions(within(item).getByLabelText("Status"), "done");
    // Done items leave the open list, and are found under Closed.
    await screen.findByText("Nothing here yet.");
    await user.click(screen.getByRole("tab", { name: "Closed" }));
    expect(await screen.findByRole("article", { name: /Suggestion/ })).toBeInTheDocument();
  });

  it("asks not to write personal details", async () => {
    const user = userEvent.setup();
    renderApp("/feedback");
    await screen.findByRole("heading", { level: 1, name: "Feedback" });
    expect(screen.getAllByText(/don't write ID numbers, bank details or passwords/).length).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: "Report a problem" }));
    expect(within(screen.getByRole("dialog")).getByText(/don't write ID numbers/)).toBeInTheDocument();
  });
});
