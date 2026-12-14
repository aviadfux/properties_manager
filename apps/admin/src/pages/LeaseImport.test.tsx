// The lease import screen with the server's answers stood in (the sample cannot read leases): what was
// read fills the form, a person corrects it, and exactly what they confirmed is sent. Invented data.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { LeaseImportInput, LeaseReading } from "@/data/api";
import { renderApp } from "@/test/utils";

const found = (value: string | number) => ({ value, line: String(value), how: "label" as const });

const reading: LeaseReading = {
  language: "he",
  tenants: [
    { kind: found("individual"), name: found("Noa Bar"), phone: found("+972501112233"), email: found("noa@example.com"), matches: [] },
    { kind: found("individual"), name: found("Eli Bar"), phone: found("+972501112244"), matches: [{ id: "t3", number: 203, name: "Eli Bar", by: "phone" }] },
  ],
  landlord: { kind: found("individual"), name: found("Dana Owner"), matches: [] },
  terms: { startDate: found("2027-01-01"), endDate: found("2027-12-31"), monthlyRentMinor: found(550000) },
  properties: [{ text: found("Herzl 99 apt 4, Holon"), parts: { address: "Herzl 99", unit: "4", city: "Holon", floor: 2 } }],
  warnings: ["no_end"],
};

const sent: LeaseImportInput[] = [];

vi.mock("@/data/api", async (original) => ({
  ...(await original<typeof import("@/data/api")>()),
  readContractText: vi.fn(async () => ({ kind: "lease", lease: reading })),
  readPdfText: vi.fn(async () => ({ text: "the text of a PDF lease", recognizedPages: 2, unreadPages: 1 })),
  checkLeaseImport: vi.fn(async () => [{ code: "landlord_not_owner", level: "warning" }]),
  importLease: vi.fn(async (input: LeaseImportInput) => {
    sent.push(input);
    return { propertyId: "p1", propertyCreated: true, tenantIds: ["tx", "t3"], created: [true, false], filled: [[], []], leaseIds: ["l90", "l91"] };
  }),
}));

describe("importing a lease", () => {
  beforeEach(() => {
    sent.length = 0;
  });

  it("fills the form from the reading, and saves what the person confirmed", async () => {
    const user = userEvent.setup();
    renderApp("/tenants/import");
    await user.type(await screen.findByLabelText("or paste the lease's text"), "a lease");
    await user.click(screen.getByRole("button", { name: "Read the details" }));

    expect(await screen.findByDisplayValue("Noa Bar")).toBeInTheDocument();
    expect(screen.getByText(/No end date found/)).toBeInTheDocument();
    expect(screen.getByText(/Several tenants on one lease/)).toBeInTheDocument();
    expect(screen.getByLabelText("Address")).toHaveValue("Herzl 99");
    // The one match is chosen; the person can still say it is someone new.
    expect(screen.getAllByLabelText("Already in the system?")[1]).toHaveValue("t3");

    await user.clear(screen.getByLabelText("Monthly rent (₪)"));
    await user.type(screen.getByLabelText("Monthly rent (₪)"), "5600");
    await user.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByText(/not the property's recorded owner/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/Saved: 2 lease rows, one new tenant, and a new property/)).toBeInTheDocument();
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({
      tenants: [
        { tenant: { kind: "individual", name: "Noa Bar", phone: "+972501112233", email: "noa@example.com", preferredLanguage: "he" } },
        { tenant: { name: "Eli Bar" }, existingTenantId: "t3" },
      ],
      property: { new: { kind: "apartment", address: "Herzl 99", city: "Holon", unit: "4", floor: 2 } },
      startDate: "2027-01-01",
      endDate: "2027-12-31",
      monthlyRentMinor: 560000,
      landlord: { name: "Dana Owner" },
    });
    expect(sent[0].tenants[0].existingTenantId).toBeUndefined();
  });

  it("reads a PDF file through the server, and says when it was a scan", async () => {
    const user = userEvent.setup();
    const { readContractText, readPdfText } = await import("@/data/api");
    renderApp("/tenants/import");
    await user.upload(await screen.findByLabelText(/Lease file/), new File(["%PDF-1.7 ..."], "lease.pdf", { type: "application/pdf" }));
    expect(await screen.findByDisplayValue("Noa Bar")).toBeInTheDocument();
    expect(readPdfText).toHaveBeenCalledTimes(1);
    expect(readContractText).toHaveBeenLastCalledWith("the text of a PDF lease", "lease");
    // A scan: the person is told to check with extra care, and which pages were not read.
    expect(screen.getByRole("note")).toHaveTextContent("2 scanned pages were read by text recognition");
    expect(screen.getByRole("note")).toHaveTextContent("One scanned page could not be read");
  });

  it("does not call the file damaged when the server fails", async () => {
    const user = userEvent.setup();
    const { readPdfText } = await import("@/data/api");
    vi.mocked(readPdfText).mockRejectedValueOnce(new Error("network"));
    renderApp("/tenants/import");
    await user.upload(await screen.findByLabelText(/Lease file/), new File(["%PDF-1.7 ..."], "lease.pdf", { type: "application/pdf" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the server");
    expect(screen.queryByText(/damaged/)).not.toBeInTheDocument();
  });
});
