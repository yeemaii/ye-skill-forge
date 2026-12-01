#!/usr/bin/env python3
"""
反馈解析器 - 核心改进功能
"""

import json
import re
from pathlib import Path


class FeedbackParser:
    """
    解析各种形式的用户反馈
    支持：文本、文件引用、对话记录、使用样本
    """

    def __init__(self):
        self.feedback = {
            "issues": [],      # 问题列表
            "examples": [],    # 使用案例
            "good": [],        # 好的做法（应保留）
            "suggestions": []  # 改进建议
        }

    def parse(self, inputs, base_dir="."):
        """
        统一解析入口

        Args:
            inputs: 可以是字符串、字符串列表、或混合
            base_dir: 文件引用的基础目录

        Returns:
            解析后的反馈字典
        """
        if isinstance(inputs, str):
            inputs = [inputs]

        self.feedback = {
            "issues": [],
            "examples": [],
            "good": [],
            "suggestions": [],
        }

        for input_item in inputs:
            # 处理文件引用（@filename）
            if self._is_file_reference(input_item):
                file_path = self._resolve_file_path(input_item, base_dir)
                if not file_path.is_file():
                    raise FileNotFoundError(f"Feedback file not found: {file_path}")
                if file_path.stat().st_size > 1_000_000:
                    raise ValueError(f"Feedback file exceeds the 1 MB limit: {file_path}")
                content = file_path.read_text(encoding="utf-8-sig")
                self._parse_content(content)
            else:
                # 直接解析文本
                self._parse_content(input_item)

        return self.feedback

    def _is_file_reference(self, text):
        """判断是否是文件引用"""
        return text.strip().startswith('@')

    def _resolve_file_path(self, reference, base_dir):
        """Resolve a referenced feedback file without allowing directory escape."""
        root = Path(base_dir).expanduser().resolve()
        referenced = Path(reference.strip()[1:]).expanduser()
        candidate = referenced if referenced.is_absolute() else root / referenced
        candidate = candidate.resolve()
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise ValueError("Feedback file references must stay inside the skill directory") from exc
        return candidate

    def _parse_content(self, content):
        """
        从内容中提取信息
        """
        # 1. 提取问题
        issues = self._extract_issues(content)
        self.feedback["issues"].extend(issues)

        # 2. 提取使用案例
        examples = self._extract_examples(content)
        self.feedback["examples"].extend(examples)

        # 3. 提取好的做法
        good = self._extract_good_practices(content)
        self.feedback["good"].extend(good)

        # 4. 提取建议
        suggestions = self._extract_suggestions(content)
        self.feedback["suggestions"].extend(suggestions)

    _SECTION_LABELS = (
        r"(?:问题|bug|错误|issue|problem|"
        r"好的|保留|正确|优点|good|keep|correct|"
        r"建议|希望|应该|可以改成|改进|suggestion)"
    )
    _DIALOGUE_LABELS = r"(?:user|用户|agent|助手|ai|输入|输出|期望|实际|input|output|expected|actual)"
    _POSITIVE_IDIOM_RE = re.compile(
        r"(?:"
        r"没有(?:任何)?(?:问题|错误|报错|异常|故障|缺陷|遗漏|漏掉|必要|毛病)"
        r"|无(?:任何)?(?:问题|报错|错误|遗漏)"
        r"|不太(?:慢|长|啰嗦|差|乱|多|短)"
        r"|太(?:好了?|棒|赞|强|快|准|实用|方便|稳定|满意|喜欢|感谢|清晰|简洁|准确)"
        r"|\b(?:not\s+too|nothing\s+missing|no\s+missing|without\s+missing|no\s+(?:issues?|problems?|errors?|bugs?))\b"
        r"|\btoo\s+(?:good|great|fast|nice|clean|helpful|clear)\b"
        r")",
        re.IGNORECASE,
    )

    def _split_labeled_segments(self, content):
        segments = []
        split_re = re.compile(
            rf"(?:(?<=[。！？.!?，,;；])\s*(?={self._SECTION_LABELS}[:：])"
            rf"|(?<=[。！？.!?;；])\s*(?={self._DIALOGUE_LABELS}[:：])"
            rf"|(?<![:：\s])\s+(?={self._SECTION_LABELS}[:：]))",
            re.IGNORECASE,
        )
        for raw_line in content.splitlines():
            parts = split_re.split(raw_line)
            for part in parts:
                cleaned = re.sub(r"^\s*[-*]\s*", "", part).strip()
                if cleaned:
                    segments.append(cleaned)
        return segments

    def _extract_issues(self, content):
        """
        提取问题描述

        识别模式：
        - "问题："、"Problem:"
        - "bug"、"错误"
        - "不应该"、"shouldn't"
        - "太..."、"too..."
        - "缺少"、"missing"
        """
        issues = []
        explicit_pattern = re.compile(r"^(?:问题|bug|错误|issue|problem)[:：]\s*(.+)$", re.IGNORECASE)
        non_issue_label = re.compile(
            r"^(?:好的|保留|正确|优点|good|keep|correct|"
            r"建议|希望|应该|可以改成|改进|suggestion|"
            r"user|用户|agent|助手|ai|输入|输出|期望|实际|input|output|expected|actual)[:：]",
            re.IGNORECASE,
        )
        broad_pattern = re.compile(r"(?:不应该|太|缺少|没有|\btoo\b|\bmissing\b|\bshouldn't\b|\bshould\s+not\b)", re.IGNORECASE)

        for line in self._split_labeled_segments(content):
            explicit = explicit_pattern.match(line)
            if explicit:
                description = explicit.group(1).strip().rstrip("。！？.!?，,;；").strip()
                original_type = "explicit"
            elif not non_issue_label.match(line):
                matched_clauses = []
                for clause in re.split(r"[，,;；。！？.!?]+", line):
                    clause = clause.strip()
                    if not clause:
                        continue
                    masked = self._POSITIVE_IDIOM_RE.sub("", clause)
                    if broad_pattern.search(masked):
                        matched_clauses.append(clause)
                if not matched_clauses:
                    continue
                description = line.rstrip("。！？.!?，,;；").strip() if len(matched_clauses) > 1 else matched_clauses[0]
                original_type = "inferred"
            else:
                continue

            if len(description) > 3:
                issues.append({
                    "description": description,
                    "type": self._classify_issue_type(description),
                    "source": "user_feedback",
                    "original_type": original_type,
                })

        return issues

    def _classify_issue_type(self, description):
        """
        自动分类问题类型（优先识别触发、边界与性能，再识别输出与缺失功能）
        """
        desc_lower = description.lower()

        # 触发相关（优先于“没有/缺少”等泛词）
        if any(word in desc_lower for word in (
            "触发", "没反应", "误触", "路由", "trigger", "false positive", "false negative",
            "shouldn't activate", "wrongly activated", "wrongly routed", "misrouted",
            "misroute", "wrong route", "route to", "routed to", "routing",
        )) or ("不该" in desc_lower and any(word in desc_lower for word in ("触发", "调用", "激活", "启动", "响应", "运行", "路由"))):
            if any(word in desc_lower for word in (
                "不该", "不应该", "误触发", "误触", "错误地", "false positive",
                "shouldn't", "should not", "wrongly", "over-trigger", "unintended",
            )):
                return "trigger_false_positive"
            if any(word in desc_lower for word in (
                "没反应", "没触发", "没有触发", "未触发", "漏触发", "不工作",
                "false negative", "didn't trigger", "did not trigger", "not trigger", "missed", "under-trigger",
            )):
                return "trigger_false_negative"
            return "trigger_accuracy"

        # 边界相关
        if any(word in desc_lower for word in (
            "不清楚", "搞混", "什么时候用", "边界", "范围不清",
            "boundary", "scope", "ambiguous", "confused", "out of scope", "out-of-scope",
        )):
            return "boundary_unclear"

        # 性能相关
        if any(word in desc_lower for word in (
            "太慢", "卡顿", "时间长", "性能", "slow", "latency", "timeout", "performance",
        )):
            return "performance"

        # 输出相关
        if any(word in desc_lower for word in (
            "输出", "结果", "报告", "格式", "啰嗦", "太长", "太短", "冗余",
            "output", "result", "report", "format", "response", "verbose",
            "wordy", "too long", "too brief", "too short", "redundant",
        )):
            if any(word in desc_lower for word in (
                "太长", "啰嗦", "太多", "冗余", "verbose", "wordy", "too long", "redundant", "bloated",
            )):
                return "output_too_verbose"
            if any(word in desc_lower for word in (
                "太短", "不够", "太简单", "too short", "too brief", "too terse",
            )):
                return "output_too_brief"
            return "output_format"

        # 功能相关
        if any(word in desc_lower for word in (
            "没有", "缺少", "不支持", "希望有", "需要",
            "missing", "lack", "unsupported", "doesn't support", "does not support",
        )):
            return "missing_feature"

        return "general"

    def _extract_examples(self, content):
        """
        提取使用案例

        识别模式：
        - "案例"、"Example"
        - "我说...结果..."
        - "输入...输出..." / "Input:...Output:..."
        - "User:...Agent:..."
        """
        examples = []

        stop_labels = (
            r"(?:User|用户|输入|Input|期望|Expected|实际|Actual|"
            r"问题|bug|错误|issue|problem|"
            r"好的|保留|正确|优点|good|keep|correct|"
            r"建议|希望|应该|可以改成|改进|suggestion)[:：]"
        )
        # 对话格式
        conversation_pattern = rf"(?:User|用户)[:：]\s*(.+?)\s*(?:Agent|助手|AI)[:：]\s*(.+?)(?={stop_labels}|$)"
        matches = re.findall(conversation_pattern, content, re.DOTALL | re.IGNORECASE)
        for user_input, agent_output in matches:
            examples.append({
                "type": "conversation",
                "input": user_input.strip(),
                "output": agent_output.strip()
            })

        # 输入输出格式
        io_pattern = rf"(?:输入|Input)[:：]\s*(.+?)\s*(?:输出|Output)[:：]\s*(.+?)(?={stop_labels}|$)"
        matches = re.findall(io_pattern, content, re.DOTALL | re.IGNORECASE)
        for input_text, output_text in matches:
            examples.append({
                "type": "input_output",
                "input": input_text.strip(),
                "output": output_text.strip()
            })

        # 期望格式
        expect_pattern = rf"(?:期望|Expected)[:：]\s*(.+?)(?={stop_labels}|$)"
        matches = re.findall(expect_pattern, content, re.DOTALL | re.IGNORECASE)
        for expected in matches:
            examples.append({
                "type": "expectation",
                "expected": expected.strip()
            })

        return examples

    def _extract_good_practices(self, content):
        """
        提取好的做法（应该保留）

        识别模式：
        - "好的"、"Good"
        - "保留"、"keep"
        - "正确"、"correct"
        """
        good = []
        pattern = re.compile(r"^(?:好的|保留|正确|优点|good|keep|correct)[:：]\s*(.+)$", re.IGNORECASE)
        for segment in self._split_labeled_segments(content):
            match = pattern.match(segment)
            if not match:
                continue
            text = match.group(1).strip().rstrip("。！？.!?，,;；").strip()
            if text and len(text) > 3:
                good.append(text)
        return good

    def _extract_suggestions(self, content):
        """
        提取改进建议

        识别模式：
        - "建议"、"Suggestion"
        - "希望"、"want"
        - "应该"、"should"
        - "可以改成"、"could be"
        """
        suggestions = []
        pattern = re.compile(r"^(?:建议|希望|应该|可以改成|改进|suggestion)[:：]\s*(.+)$", re.IGNORECASE)
        for segment in self._split_labeled_segments(content):
            match = pattern.match(segment)
            if not match:
                continue
            text = match.group(1).strip().rstrip("。！？.!?，,;；").strip()
            if text and len(text) > 3:
                suggestions.append(text)
        return suggestions

    def summarize(self):
        """生成反馈摘要"""
        return {
            "total_issues": len(self.feedback["issues"]),
            "total_examples": len(self.feedback["examples"]),
            "total_good": len(self.feedback["good"]),
            "total_suggestions": len(self.feedback["suggestions"]),
            "issue_types": self._count_issue_types()
        }

    def _count_issue_types(self):
        """统计问题类型"""
        type_count = {}
        for issue in self.feedback["issues"]:
            issue_type = issue.get("type", "general")
            type_count[issue_type] = type_count.get(issue_type, 0) + 1
        return type_count


if __name__ == "__main__":
    # 测试
    parser = FeedbackParser()

    test_feedback = """
    我在使用这个 skill 时发现几个问题：

    问题：输出太啰嗦了，每个问题都解释很长

    缺少 SQL 注入检测功能

    好的：逻辑问题检测很准确

    建议：提供简洁模式和详细模式

    User: 解释这段代码
    Agent: [触发了审查 skill]

    问题：这里不应该触发
    """

    result = parser.parse(test_feedback)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print("\n摘要:")
    print(json.dumps(parser.summarize(), indent=2, ensure_ascii=False))
