import type { CleaningPlan, CleaningSection } from "@/types/api";
import { label, number } from "@/lib/format";
import { Badge, DataTable, Empty, Evidence, Section, Severity } from "./ui";
export function CleaningView({
  plan,
  cleaning,
}: {
  plan: CleaningPlan | null;
  cleaning?: CleaningSection;
}) {
  return (
    <>
      <div className="notice">
        <div>
          <strong>
            {cleaning?.execution_status === "executed"
              ? "Execution audit available"
              : "Recommendations are not executions"}
          </strong>
          <p>
            {cleaning?.cleaning_summary ??
              "These are recommendations, not a record of changes. Use the cleaning overview to execute approved actions and inspect the saved execution audit."}
          </p>
        </div>
      </div>
      {plan ? (
        <>
          <p className="muted">{plan.summary}</p>
          {[
            {
              title: "Recommended actions",
              description:
                "Eligible for explicit execution; not automatically applied.",
              items: plan.actions,
            },
            {
              title: "Needs review",
              description: "These decisions require review before any action.",
              items: plan.review_items,
            },
            {
              title: "Abstained",
              description:
                "The engine withheld an action based on the available evidence.",
              items: plan.abstentions,
            },
          ].map((group) => (
            <Section
              key={group.title}
              title={group.title}
              description={group.description}
            >
              {group.items.length ? (
                <div className="decision-list">
                  {group.items.map((action) => (
                    <article key={action.action_id} className="decision">
                      <div className="item-heading">
                        <h3>
                          {action.operation_type
                            ? label(action.operation_type)
                            : "Contextual guidance"}
                        </h3>
                        <Severity value={action.decision} />
                      </div>
                      <p>{action.reason}</p>
                      <div className="meta-line">
                        <span>{action.column_name ?? "Dataset-wide"}</span>
                        <span>Priority {action.priority}</span>
                        <Badge>
                          {action.decision === "apply"
                            ? "Proposed · execution not inferred"
                            : "Not executed by this recommendation"}
                        </Badge>
                      </div>
                      <Evidence
                        value={{
                          evidence: action.evidence,
                          parameters: action.parameters,
                          issue_ids: action.issue_ids,
                        }}
                      />
                    </article>
                  ))}
                </div>
              ) : (
                <Empty title={`No ${group.title.toLowerCase()}`}>
                  The backend has no items in this decision group.
                </Empty>
              )}
            </Section>
          ))}
        </>
      ) : (
        <Empty title="Cleaning plan unavailable">
          No proposed cleaning plan was supplied with this report.
        </Empty>
      )}
      {cleaning?.execution_result && (
        <Section
          title="Recorded execution"
          description="This audit is separate from the proposals above."
        >
          <Badge tone="success">
            Executed · {cleaning.executed_action_count} operations
          </Badge>
          <DataTable
            caption="Cleaning execution audit"
            headers={[
              "Operation",
              "Column",
              "Rows before",
              "Rows after",
              "Affected rows",
              "Status",
            ]}
          >
            {cleaning.execution_result.audit_log.map((audit) => (
              <tr key={audit.operation_id}>
                <td>
                  {label(audit.operation_type)}
                  <Evidence value={audit} title="Full audit" />
                </td>
                <td>{audit.column_name ?? "Dataset-wide"}</td>
                <td>{number(audit.rows_before)}</td>
                <td>{number(audit.rows_after)}</td>
                <td>{number(audit.rows_affected)}</td>
                <td>
                  {audit.validation.passed
                    ? "Validation passed"
                    : "Validation failed"}
                </td>
              </tr>
            ))}
          </DataTable>
        </Section>
      )}
    </>
  );
}
