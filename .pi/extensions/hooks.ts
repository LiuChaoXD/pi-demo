// All pi lifecycle hooks, implemented in JS/TS inside pi's own process.
//
// pi loads this file with jiti at startup: no build step, no npm install.
// Place it in <agentDir>/extensions/ and export a default factory:
//   export default function (pi: ExtensionAPI) {}
//
// Convention: return undefined to leave pi's default behaviour alone; return a
// result object only when you want to intervene.
//
// | event                | kind     | result fields                                    |
// |----------------------|----------|--------------------------------------------------|
// | session_start        | notify   | ignored                                          |
// | session_shutdown     | notify   | ignored                                          |
// | agent_end            | notify   | ignored                                          |
// | session_compact      | notify   | ignored                                          |
// | input                | gate/edit| {action:"continue"|"transform"|"handled", text?} |
// | before_agent_start   | edit     | {systemPrompt}                                   |
// | tool_call            | gate/edit| {block?, reason?, input? (mutated in place)}       |
// | tool_result          | edit     | {content?, details?, isError?}                    |
// | message_end          | edit     | {message}                                        |
// | session_before_compact | gate   | {cancel}                                         |
// | turn_end             | boundary | {entries?, continue?}                            |
// | agent_before_settle  | boundary | {entries?, continue?}                            |

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const MAX_STOP_ATTEMPTS = 2;

/** Commands that are blocked outright. Real rules should be stricter than this. */
const DANGEROUS = /\brm\s+-[a-z]*r[a-z]*f|\bgit\s+reset\s+--hard\b|\bdrop\s+database\b/i;

const FENCE = /```json\s*(\{[\s\S]*?\})\s*```/;

function log(line: string): void {
	process.stderr.write(`[hook] ${line}\n`);
}

function textOf(content: unknown): string {
	if (typeof content === "string") return content;
	if (!Array.isArray(content)) return "";
	return content
		.filter((block) => block && block.type === "text")
		.map((block) => String(block.text ?? ""))
		.join("\n");
}

function lastAssistantText(messages: readonly unknown[]): string {
	for (let index = messages.length - 1; index >= 0; index--) {
		const message = messages[index] as { role?: string; content?: unknown } | undefined;
		if (message?.role === "assistant") return textOf(message.content);
	}
	return "";
}

/** Returns a problem description, or undefined when the output is acceptable. */
function checkOutputFormat(text: string): string | undefined {
	if (!text.trim()) return "the final answer is empty.";

	const match = FENCE.exec(text);
	if (!match) {
		return 'the final answer must contain a ```json block shaped like {"summary": "<one sentence>", "confidence": <number between 0 and 1>}.';
	}

	let data: unknown;
	try {
		data = JSON.parse(match[1]);
	} catch (error) {
		return `the last \`\`\`json block is not valid JSON: ${String(error)}.`;
	}

	if (typeof data !== "object" || data === null || Array.isArray(data)) {
		return "the ```json block must be an object.";
	}

	const record = data as Record<string, unknown>;
	const problems: string[] = [];

	if (typeof record.summary !== "string" || record.summary.trim() === "") {
		problems.push("summary must be a non-empty string");
	}

	const confidence = record.confidence;
	if (typeof confidence !== "number" || Number.isNaN(confidence)) {
		problems.push("confidence must be a number");
	} else if (confidence < 0 || confidence > 1) {
		problems.push("confidence must be between 0 and 1");
	}

	return problems.length > 0 ? `${problems.join("; ")}.` : undefined;
}

export default function hooks(pi: ExtensionAPI): void {
	// Reset per user input, otherwise the second prompt in a session starts exhausted.
	let stopAttempts = 0;
	let turnCount = 0;

	// ---------------- notifications
	pi.on("session_start", (event) => {
		log(`session_start reason=${event.reason}`);
	});
	pi.on("session_shutdown", () => {
		log("session_shutdown");
	});
	pi.on("agent_end", (event) => {
		log(`agent_end messages=${event.messages.length}`);
	});
	pi.on("session_compact", () => {
		log("session_compact");
	});

	// ---------------- input: rewrite or swallow
	pi.on("input", (event) => {
		stopAttempts = 0;
		turnCount = 0;

		if (event.text.trim() === "/now") {
			log("input transformed: /now");
			return { action: "transform" as const, text: "Run this immediately. Do not explain." };
		}
		return undefined;
	});

	// ---------------- system prompt: return { systemPrompt } to replace it
	pi.on("before_agent_start", () => {
		return undefined;
	});

	// ---------------- before a tool runs: block or patch arguments in place
	pi.on("tool_call", (event) => {
		if (event.toolName !== "bash") return undefined;

		const command = String((event.input as Record<string, unknown>).command ?? "");
		if (DANGEROUS.test(command)) {
			log(`tool_call blocked: ${command}`);
			return { block: true, reason: `blocked by Python-side guard: ${command}` };
		}

		// To patch arguments: Object.assign(event.input, { timeout: 30 });
		return undefined;
	});

	// ---------------- after a tool runs: patch content / details / isError
	pi.on("tool_result", (event) => {
		log(`tool_result ${event.toolName} isError=${event.isError}`);
		return undefined;
	});

	// ---------------- before a message is stored: replace it (text-only messages)
	pi.on("message_end", () => {
		return undefined;
	});

	// ---------------- before compaction: return { cancel: true } to stop it
	pi.on("session_before_compact", () => {
		return undefined;
	});

	// ---------------- end of a turn: may request another turn
	pi.on("turn_end", () => {
		turnCount += 1;
		return undefined;
	});

	// ---------------- final boundary: output format gate
	pi.on("agent_before_settle", (event) => {
		if (stopAttempts >= MAX_STOP_ATTEMPTS) return undefined;

		const text = lastAssistantText(event.context?.llmMessages ?? []);
		if (!text.trim()) return undefined;

		const problem = checkOutputFormat(text);
		if (!problem) {
			log(`stop: format check passed (after turn ${turnCount})`);
			return undefined;
		}

		stopAttempts += 1;
		log(`stop: format check failed (attempt ${stopAttempts})`);

		return {
			entries: [
				...(event.entries ?? []),
				{
					type: "custom_message" as const,
					customType: "format_gate",
					// custom_message enters the model context as a user message, so the model sees it
					content: `Your final answer failed the output format check: ${problem}\nRewrite the final answer. Adjust the format only; do not repeat tool calls you already ran.`,
					display: true,
				},
			],
			continue: true,
		};
	});
}
