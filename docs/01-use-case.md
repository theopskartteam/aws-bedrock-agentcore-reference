# The use case: NovaBank loan applications

## The requirement

NovaBank is a mid-size bank. Customers apply for **personal loans** and **vehicle loans**.

Today a customer fills a long form. Then an analyst:

1. opens the ID scan and payslip and checks them,
2. reads two policy documents to find the rules for that loan,
3. looks up the credit score and works out the monthly payment and debt-to-income ratio,
4. checks fraud signals (income that does not match the payslip, too many recent applications),
5. makes a recommendation and writes a letter explaining it.

Most of that time is reading, looking things up and typing. Very little of it is judgement. The bank wants:

| Need | Why |
|---|---|
| Customer describes the loan in plain words, in a chat | Forms lose customers |
| Every application checked the same way, in minutes | Today it takes days and varies by analyst |
| Every recommendation cites the policy rule behind it | Auditors ask |
| A human makes every final decision | The bank is legally responsible |
| Nothing the customer types can make the system approve a loan | Customers will try |
| Cost and speed visible per application | The business needs to know what each one costs |

## Why not a normal application?

A normal application is great at calculations and fixed rules. NovaBank already has that part as plain code. Three parts of the job are different:

| Part | Why normal code struggles | What an agent does |
|---|---|---|
| Understanding "I want a car loan, 20k, about four years, I earn six thousand something" | A form needs every field in its own box. Free text needs a parser for every way people write | Reads the chat, asks for what is missing, fills the form |
| Reading the loan policy | The rules are written as prose and change often. Rules in code mean a developer and a release every time | Reads the current policy text, extracts the limits and rates |
| Explaining the decision | A template cannot adapt to ten different reasons | Writes a clear letter that matches the real reasons |

## What the agents do and what they must not do

| | Does | Never does |
|---|---|---|
| **Code** | Payment maths, income and score limits, rate limits per customer, the final rule check | Reads free text |
| **Agents** | Reads chat, documents and policy. Calls tools. Recommends. Writes the letter | Approves a loan. Calls a tool it was not given |
| **Human underwriter** | Makes the decision | |

If an agent recommends something the rules do not allow, **the rules win** and the override is logged. If an agent asks for a tool it is not allowed to use, the call is **denied and logged**.

## Why six agents, not one

- **Least privilege.** The document agent can read documents and nothing else. The decision agent can calculate but cannot approve. One big agent would hold every permission.
- **Visible cost and failure.** When something slows down or fails you can see which agent it was.
- **Independent changes.** Each can be deployed, versioned and rolled back alone.

## Why a fixed workflow, not a free-running agent

The steps are known: documents and policy, then credit, then compliance, then decision. Code runs the steps and agents do the work inside each one. That is cheaper, faster, easy to audit, and cannot wander off. Use a free-running agent only where the path is genuinely unknown.

## What this means for you as a platform engineer

NovaBank is an ordinary web application plus a new kind of component. The new component fails in new ways: it can be slow, expensive, tricked, or wrong while looking healthy. Running it in production raises the twelve questions this series answers.
