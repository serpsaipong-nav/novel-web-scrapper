## Soda Docs

Find what you need, explore the APIs, or start with the quickstart.

[Quickstart](/soda-documentation/get-started/quickstart)[Soda AI](/soda-documentation/soda-ai/overview)[Contract Language reference](/soda-documentation/developer-tools/contract-language-reference)[Soda APIs](https://docs.soda.io/apis/)

---

### Work with Soda

Find data quality issues, understand why they happened, and fix them at the source.

1 → FIND

**Detect issues**

Catch the problems you expect and the ones you don't.

[Data contracts](/soda-documentation/find/data-testing/cloud-managed-data-contracts) [Metric monitoring](/soda-documentation/find/data-observability/metric-monitoring-dashboard)

2 → UNDERSTAND

**Investigate**

Dig into failures down to the rows and find the root cause.

[Analyze results](/soda-documentation/understand/analyze-monitor-and-check-results) [Dataset page](/soda-documentation/understand/manage-issues/browse-datasets/dataset-page)[Diagnostics warehouse](/soda-documentation/understand/diagnostics-warehouse)

3 → FIX

**Respond**

Alert the right people and track issues to resolution.

[Notifications](/soda-documentation/fix/notifications) [Incidents](/soda-documentation/fix/incidents) [Ownership](/soda-documentation/govern/dataset-attributes-and-responsibilities)

---

DATA RECONCILIATION

### Prove your data arrived intact

Compare a target dataset against one or more sources, from row counts and aggregates down to individual records. Use it to sign off a migration, validate a pipeline run, or keep systems in sync.

[Data reconciliation](/soda-documentation/find/data-testing/data-reconciliation)

[Reconciliation checks syntax](/soda-documentation/developer-tools/contract-language-reference/reconciliation-checks)

```
dataset: snowflake/analytics/public/orders

reconciliation:
  sources:
    - name: legacy
      dataset: mysql/shop/public/orders
  checks:
    - row_count_diff:
        source: legacy
        threshold:
          must_be_less_than: 1
```

---

### Build with Soda

**Soda AI**

Let AI agents write contracts and find root causes.

[Soda MCP](/soda-documentation/soda-ai/soda-mcp) [BYOK](/soda-documentation/soda-ai/bring-your-own-key-byok)

**Integrate**

Connect Soda to your catalog, chat, and ticketing tools.

[Integrations](/soda-documentation/integrate/integrations) [Slack](/soda-documentation/integrate/slack) [Collibra](/soda-documentation/integrate/collibra)

**Developer tools**

Work with Soda from code, the CLI, and the API.

[Soda CLI reference](/soda-documentation/developer-tools/soda-cli-reference) [Data source reference](/soda-documentation/developer-tools/data-source-reference-for-soda-core) [Python libraries](/soda-documentation/connect/deployment-options/soda-python-libraries)

---

### Set up and manage Soda

Deploy Soda, connect your data, and decide who owns what.

**Deploy**

Choose where your scans run.

[Soda-hosted Runner](/soda-documentation/connect/deployment-options#soda-hosted) [Self-hosted Runner](/soda-documentation/connect/deployment-options#self-hosted-runner) [Python libraries](/soda-documentation/connect/deployment-options#soda-python-libraries)

**Connect**

Bring your data sources and datasets into Soda.

[Via Soda Cloud](/soda-documentation/connect/onboard-data-sources-and-datasets/onboard-datasets-on-soda-cloud) [Via Soda Core](/soda-documentation/connect/onboard-data-sources-and-datasets/via-soda-core) [Supported data sources](/soda-documentation/get-started/quickstart/supported-data-sources)

**Govern**

Control who owns, sees, and changes what.

[Admin settings](/soda-documentation/govern/organization-and-admin-settings) [Roles](/soda-documentation/govern/organization-and-admin-settings/global-and-dataset-roles) [Attributes & responsibilities](/soda-documentation/govern/dataset-attributes-and-responsibilities)
