import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ChannelBadge } from "@/components/Channel";
import { DeleteButton } from "@/components/DeleteButton";
import { History } from "@/components/History";
import { Icon } from "@/components/icons";
import { SensitiveValue } from "@/components/Sensitive";
import { IssueTable } from "@/components/IssueTable";
import { Badge, Card, Empty, EntityLink, Fields, Loaded, Ltr, PageHeader, Table, Tabs, Td } from "@/components/ui";
import { deleteCustomer, getCustomer, listAgreements, listCustomers, listPaymentRequests } from "@/data/api";
import { useI18n } from "@/i18n";
import { AgreementTable } from "./Agreements";
import { primary, secondary } from "./Forms";
import { PaymentRequestTable } from "./Payments";
import { PropertyTable } from "./Properties";

export function Customers() {
  const { t, fmt } = useI18n();
  const query = useQuery({ queryKey: ["customers"], queryFn: listCustomers });
  return (
    <>
      <PageHeader
        title={t.customers.title}
        intro={t.customers.intro}
        actions={
          <Link to="/agreements/import" className={primary}>
            <Icon name="upload" className="h-4 w-4" />
            {t.customers.importAgreement}
          </Link>
        }
      />
      <Loaded query={query}>
        {(rows) => (
          <Table head={[t.common.number, t.common.name, t.common.phone, t.customers.properties, t.customers.tenants, t.customers.openIssues]}>
            {rows.map((c) => (
              <tr key={c.id}>
                <Td className="text-muted">{c.number}</Td>
                <Td>
                  <EntityLink to={`/customers/${c.id}`}>{c.name}</EntityLink>
                  <div className="text-xs text-muted">{t.kinds[c.kind]}</div>
                </Td>
                <Td>
                  <Ltr>{fmt.phone(c.phone)}</Ltr>
                </Td>
                <Td>{c.properties}</Td>
                <Td>{c.tenants}</Td>
                <Td>
                  <span className="font-semibold">{c.openIssues}</span>
                  {c.urgentIssues > 0 && (
                    <span className="ms-2">
                      <Badge color="red">{t.dashboard.urgentCount(c.urgentIssues)}</Badge>
                    </span>
                  )}
                </Td>
              </tr>
            ))}
          </Table>
        )}
      </Loaded>
    </>
  );
}

type Tab = "properties" | "tenants" | "issues" | "payments" | "agreements" | "history" | "details";

export function CustomerDetail() {
  const { id = "" } = useParams();
  const { t, fmt } = useI18n();
  const query = useQuery({ queryKey: ["customer", id], queryFn: () => getCustomer(id) });
  const [tab, setTab] = useState<Tab>("issues");
  const navigate = useNavigate();
  const payments = useQuery({ queryKey: ["payment-requests", "customer", id], queryFn: () => listPaymentRequests({ status: "all", customerId: id }) });
  const agreements = useQuery({ queryKey: ["agreements", "customer", id], queryFn: () => listAgreements({ customerId: id }) });

  return (
    <Loaded query={query}>
      {({ customer: c, properties, tenants, issues, pastProperties, history }) => {
        const openIssues = issues.filter((i) => i.status !== "closed" && i.status !== "cancelled");
        return (
          <>
            <PageHeader
              title={c.name}
              intro={`${t.kinds[c.kind]} · #${c.number}`}
              actions={
                <div className="flex flex-wrap gap-2 text-sm">
                  <a href={`tel:${c.phone}`} className="rounded-full border border-brand-200 px-4 py-1.5 font-semibold text-brand-700 hover:bg-brand-50">
                    <Ltr>{fmt.phone(c.phone)}</Ltr>
                  </a>
                  {c.email && (
                    <a href={`mailto:${c.email}`} className="rounded-full border border-brand-200 px-4 py-1.5 font-semibold text-brand-700 hover:bg-brand-50">
                      {c.email}
                    </a>
                  )}
                  <DeleteButton
                    label={t.deleting.delete}
                    busyLabel={t.deleting.deleting}
                    confirm={t.deleting.confirm.customer}
                    onDelete={() => deleteCustomer(c.id)}
                    onDone={() => navigate("/customers", { replace: true })}
                  />
                </div>
              }
            />
            <Tabs<Tab>
              label={c.name}
              active={tab}
              onChange={setTab}
              tabs={[
                { key: "issues", label: t.customers.tabs.issues, count: openIssues.length },
                { key: "properties", label: t.customers.tabs.properties, count: properties.length },
                { key: "tenants", label: t.customers.tabs.tenants, count: tenants.length },
                { key: "payments", label: t.customers.tabs.payments },
                { key: "agreements", label: t.customers.tabs.agreements, count: agreements.data?.length },
                { key: "history", label: t.customers.tabs.history },
                { key: "details", label: t.customers.tabs.details },
              ]}
            />
            <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
              {tab === "issues" && <IssueTable issues={issues} hide={["customer"]} />}
              {tab === "properties" && (
                <>
                  <PropertyTable rows={properties} hideOwner />
                  {pastProperties.length > 0 && (
                    <Card title={t.customers.pastProperties} className="mt-6">
                      <ul className="space-y-1 text-sm">
                        {pastProperties.map(({ property: p, endDate }) => (
                          <li key={p.id}>
                            <EntityLink to={`/properties/${p.id}`}>{`${p.address}, ${p.city}`}</EntityLink>
                            <span className="ms-2 text-muted">
                              {t.customers.soldOn}
                              {fmt.date(endDate)}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </Card>
                  )}
                </>
              )}
              {tab === "tenants" &&
                (tenants.length ? (
                  <Table head={[t.common.name, t.tenants.property, t.common.phone, t.customers.rent, t.customers.leaseEnds]}>
                    {tenants.map(({ tenant, lease }) => (
                      <tr key={lease.id}>
                        <Td>
                          <EntityLink to={`/tenants/${tenant.id}`}>{tenant.name}</EntityLink>
                        </Td>
                        <Td>
                          <EntityLink to={`/properties/${lease.property.id}`}>{`${lease.property.address}, ${lease.property.city}`}</EntityLink>
                        </Td>
                        <Td>
                          <Ltr>{fmt.phone(tenant.phone)}</Ltr>
                        </Td>
                        <Td>{fmt.money(lease.monthlyRentMinor)}</Td>
                        <Td>
                          {fmt.date(lease.endDate)}
                          <div className="text-xs text-muted">{t.common.inDays(lease.daysLeft)}</div>
                        </Td>
                      </tr>
                    ))}
                  </Table>
                ) : (
                  <Empty />
                ))}
              {tab === "payments" && <Loaded query={payments}>{(rows) => <PaymentRequestTable rows={rows} hideCustomer />}</Loaded>}
              {tab === "agreements" && (
                <>
                  <div className="mb-3 flex justify-end">
                    <Link to={`/agreements/new?customer=${c.id}`} className={secondary}>
                      <Icon name="agreement" className="h-4 w-4" />
                      {t.customers.newAgreement}
                    </Link>
                  </div>
                  <Loaded query={agreements}>{(rows) => <AgreementTable rows={rows} hideCustomer />}</Loaded>
                </>
              )}
              {tab === "history" && <History history={history} showProperty />}
              {tab === "details" && (
                <Card>
                  <Fields
                    items={[
                      [t.common.phone, <Ltr>{fmt.phone(c.phone)}</Ltr>],
                      [t.common.email, c.email],
                      [t.customers.taxId, c.taxId && <SensitiveValue value={c.taxId} />],
                      [t.customers.billingAddress, c.billingAddress],
                      [t.customers.preferredChannel, <ChannelBadge channel={c.preferredChannel} />],
                      [t.customers.preferredLanguage, c.preferredLanguage === "he" ? "עברית" : "English"],
                      [t.common.notes, c.notes],
                    ]}
                  />
                </Card>
              )}
            </div>
          </>
        );
      }}
    </Loaded>
  );
}
