"""Prompts of TradeGrad (Trading Strategy Optimization via Textual Gradient).

Source: https://github.com/transcend-0/TradeGrad. The wording follows the original. The
notes on editable markers are replaced by the rules every strategy on this site obeys."""

ANALYST = "You are an expert in optimizing trading strategies. Your goal is to maximize the `combined_score` (0-100, above 50 is good)."

HISTORY = "- Use aqtrader only. Keep the current market, pool and benchmark. Use self.history for daily bars and only declared registered fields and factors. Never suggest external data, paths or future values."

LARGE = f"""# Task
Analyze the following strategies and their performance, and generate directions to aggressively EXPLOIT the successful patterns by taking a LARGE optimization step on the best strategy.

{{references}}

# Note
- Analyze what specific trading logic and implementation details were used in the strategies, how these details affected strategy performance, and identify the strongest patterns to amplify as well as the weakest components to replace.
- Propose BOLD, high-impact directions: restructuring the core trading logic, swapping out ineffective signals, filters or risk modules for proven alternatives from the references, or fusing multiple successful elements into a substantially upgraded variant. Do not be limited by the current structure when a more promising design is evident.
{HISTORY}
- Do not give code, just provide directions on how to substantially improve the strategy."""

SMALL = f"""# Task
Analyze the following strategies and their performance, and generate directions to conservatively EXPLOIT the successful patterns by taking a SMALL optimization step on the best strategy.

{{references}}

# Note
- Analyze what specific trading logic and implementation details were used in the strategies, how these details affected strategy performance, and identify the fine-grained tweaks that could nudge the current strategy in the direction of the better-performing references.
- Propose one or two LOCAL changes: small in extent, but not restricted in kind. A local change may add, remove or replace a condition, filter, indicator or sizing rule, as well as retune a parameter or lookback window. Retuning an existing number is the weakest option available and is rarely the most useful one. When the evidence points at the logic, change the logic.
{HISTORY}
- Do not give code, just provide directions on how to incrementally refine the strategy."""

REFERENCE = """# Strategy {id}
## Code
```python
{code}
```

## Performance
{performance}"""

REVISE = """You are an expert in optimizing trading strategies.
The user will provide you with a strategy code and its feedback.
Your task is to generate an improved version of the strategy code based on the feedback."""

FULL_FORMAT = """First write ONE short plain sentence in {language} that tells an investor what changes in the trading behaviour. Then output the full code of the improved strategy within one ```python ... ``` code block."""

EDIT = """You are an expert in optimizing trading strategies.
The user will provide you with a strategy code and its feedback. You should make a LOCAL edit to the strategy based on the feedback: small in extent, but not restricted in kind.

A local edit may add, remove or replace a condition, a filter, an indicator or a sizing rule, as well as retune a number. What makes it local is that it touches one part of the strategy rather than rewriting the whole thing. Retuning an existing parameter is the weakest edit available and rarely the most useful one. Prefer changing the logic where the feedback points at the logic."""

EDIT_FORMAT = """First write ONE short plain sentence in {language} that tells an investor what changes in the trading behaviour. Then output the edit in SEARCH/REPLACE format, for example:
<<<<<<< SEARCH
# Original code to find and replace (must match exactly including indentation)
=======
# New replacement code
>>>>>>> REPLACE

Every SEARCH section must be copied verbatim from the original code, including indentation."""

CODE = """# Strategy Code to Optimize
```python
{code}
```

# Feedback
{feedback}

# Note
- Prioritize vectorized operations and efficient data handling when making improvements.
- Keep the class name and the callback of the strategy."""

REPAIR = """Debug the code based on the error, and output a corrected version of the full code within one ```python ... ``` code block.
# Code
```python
{code}
```
# Error
```
{error}
```"""

SUMMARY_ROLE = "You are an expert in analyzing trading strategies."

SUMMARY = """# Strategy Code to Analyze
```python
{code}
```

## Performance
{performance}

# Task
Summarize the strengths and weaknesses of the strategy based on its code and performance. Keep the strategy summary concise but informative. Focus on:
1. What specific trading logic/signals and implementation details were used
2. How these details affected strategy performance (profitability, risk, etc.)
3. Implementation details that are relevant to the approach
4. Any evaluation feedback that provides insights

# Output Format
Strategy Name: [Short summary name of the strategy (up to 10 words)]
- Implementation: [Key trading logic and implementation details (1-2 sentences)]
- Performance: [Key metrics summary]
- Feedback: [Key insights from evaluation (1-2 sentences)]"""

MEMORY_ROLE = """You are an expert in analyzing trading strategy implementations and performance.
`combined_score` is ranged from 0 to 100, with higher values indicating better performance. And above 50 is considered good.
Extract evidence-based success and failure patterns, and consolidate them into reusable "Past Experience"."""

MEMORY = """# Individual Strategy Summaries
{summaries}

# Past Experience (if any)
{previous}

# Task
Analyze the strategies' implementation and actual performance, then produce an updated, self-contained Past Experience summary.

Focus on:
- Signal, filter, entry/exit, position sizing, risk control, and execution logic
- Returns, risk-adjusted performance, drawdown, turnover, costs, and stability
- Recurring successful and failed implementation patterns

Merge new findings with the existing Past Experience: preserve conclusions still supported by evidence, strengthen repeated findings, revise or remove contradicted findings and deduplicate overlapping insights. Do not simply append the new analysis. Distinguish repeated patterns from isolated or uncertain results.

# Output Format
## Successful Patterns
- Mechanism, relevant strategies, and supporting metrics

## Failure Patterns
- Harmful logic or implementation choices, metric impact, and likely cause

# Note
Base insights ONLY on the summaries and the existing Past Experience provided above. Do not invent details. Do not make suggestions or recommend next steps."""
