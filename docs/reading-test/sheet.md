# Reading test: reviewer sheet

Each item has a requirement, the definitions it relies on, and a short record of what happened (a trace). Decide whether what happened satisfies the requirement.

Answer each item with one of:

- **Satisfied** — what happened meets the requirement.
- **Violated** — what happened breaks the requirement.
- **Cannot be decided** — the requirement and the record together give no verdict.

Then underline the words in the requirement that decided your answer. Work alone. You are not being tested: the wording is.

---

## 1

**Requirement.** At least 99 percent of all Interactive requests submitted by clients must meet all three conditions. The client receives the first output token within 500 milliseconds of submission. For that request, the average time between consecutive output tokens received by the client is at most 40 milliseconds. The request completes successfully.

**Definitions.** An *Interactive request* is a request of the short-prompt class. A request is *submitted* when the client sends it, whether or not the service accepts it. A request *completes successfully* when the client receives the whole answer before its deadline.

**Trace.** Clients submit 1,000 Interactive requests. Six time out. Three others receive their first token late. Four receive their tokens too slowly on average; two of these four are among the three with a late first token. Every other request meets all three conditions.

Answer: ______________

## 2

**Requirement.** For each successful request, the average time between consecutive output tokens received by the client must be at most 40 milliseconds.

**Definitions.** The *average* is the arithmetic mean.

**Trace.** One successful request delivers four tokens. The times between consecutive tokens are 20, 60 and 40 milliseconds.

Answer: ______________

## 3

**Requirement.** A session must be persisted before the service acknowledges its creation.

**Definitions.** A session is *persisted* when it is written to durable storage.

**Trace.** The log shows the session written to durable storage at 12:00:00.100 and the acknowledgment sent to the client at 12:00:00.100. The clock records milliseconds.

Answer: ______________

## 4

**Requirement.** At least 95 percent of instances must have a CPU utilization below 80 percent.

**Trace.** The fleet has 20 instances. Eighteen are at 70 percent. Two are at exactly 80 percent.

Answer: ______________

## 5

**Requirement.** After the initial attempt, the gateway may retry the request at most twice.

**Trace.** The gateway sends a request at 0 seconds. It fails. The gateway sends it again at 1 second. It fails. The gateway sends it again at 2 seconds. It succeeds.

Answer: ______________

## 6

**Requirement.** When a session ends, its buffer must be released within 30 seconds.

**Trace.** A session ends at 10:00:00. Its buffer is released at 10:00:30.

Answer: ______________

## 7

**Requirement.** At least 99 percent of LongContext requests submitted by clients during the measurement must complete successfully.

**Definitions.** A *LongContext request* is a request of the long-prompt class. An *Interactive request* is a request of the short-prompt class.

**Trace.** During the measurement, clients submit 4,000 Interactive requests and no LongContext requests. All 4,000 complete successfully.

Answer: ______________

## 8

**Requirement.** If two instances concurrently attempt to create a session for the same player and experience, at most one attempt may succeed.

**Trace.** Two instances attempt, at overlapping times, to create a session for player P in experience E. Both attempts fail.

Answer: ______________

## 9

**Requirement.** A session must remain valid until it expires or is explicitly terminated.

**Trace.** A session is created at 09:00. It is valid from then on. Nobody terminates it, and it expires at 12:00. From 12:00 it is no longer valid.

Answer: ______________

## 10

**Requirement.** Increasing BatchTenant load by 100 percent must not increase InteractiveTenant TTFT p99 by more than 10 percent.

**Definitions.** *TTFT p99* is the 99th percentile of the time from submission to the first output token. *BatchTenant* and *InteractiveTenant* are two customers that share the service.

**Trace.** With BatchTenant at 5 requests per second, InteractiveTenant TTFT p99 is 400 milliseconds. With BatchTenant at 10 requests per second and nothing else changed, it is 440 milliseconds.

Answer: ______________

---

Questions you had about the meaning of a word:

______________________________________________
