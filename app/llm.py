"""LLM 客户端：优先调用 OpenAI 兼容接口；离线时使用内置规则 stub 兜底。"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from .config import Settings
from .httpclient import HTTPError, request_json
from .textutil import extract_quoted_words

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


def parse_json(text: str) -> Any:
    """解析模型输出的 JSON（容忍 ```json 围栏与前后杂质文本）。"""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.startswith("json"):
            text = text[4:].lstrip("\n")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        raise LLMError("无法从模型输出中解析 JSON")
    start = min(starts)
    open_ch, close_ch = text[start], ("}" if text[start] == "{" else "]")
    depth = 0
    for i in range(start, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise LLMError("无法从模型输出中解析 JSON")


class LLMClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._headers = {"Content-Type": "application/json"}
        if settings.api_key:
            self._headers["Authorization"] = f"Bearer {settings.api_key}"
        self._usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    @property
    def offline(self) -> bool:
        return self.settings.offline or not self.settings.api_key

    # ------------------------------------------------------------------ usage 统计
    def reset_usage(self) -> None:
        """每单开始时清零：一次工单可能发多次请求（拟稿/校验/重写），需要全部累计。"""
        self._usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    def usage_snapshot(self) -> dict:
        return dict(self._usage)

    def _record_usage(self, data) -> None:
        self._usage["calls"] += 1
        usage = (data or {}).get("usage") if isinstance(data, dict) else None
        if not isinstance(usage, dict):
            return
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            try:
                self._usage[key] += int(usage.get(key) or 0)
            except (TypeError, ValueError):
                continue
        if not usage.get("total_tokens"):
            self._usage["total_tokens"] = self._usage["prompt_tokens"] + self._usage["completion_tokens"]

    def chat(self, messages, model=None, json_mode=False, temperature=0.3, max_tokens=4096) -> str:
        model = model or self.settings.main_model
        if self.offline:
            return self._offline_chat(messages)
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        url = self.settings.api_base_url.rstrip("/") + "/chat/completions"
        try:
            data = request_json("POST", url, self._headers, payload)
        except HTTPError as exc:
            if json_mode:
                # 部分网关不支持 response_format：去掉该参数重试一次
                log.debug("json_mode 请求失败，去掉 response_format 重试：%s", exc)
                payload.pop("response_format", None)
                try:
                    data = request_json("POST", url, self._headers, payload)
                except HTTPError as exc2:
                    raise LLMError(f"LLM 调用失败：{exc2}") from exc2
            else:
                raise LLMError(f"LLM 调用失败：{exc}") from exc
        self._record_usage(data)
        try:
            content = data["choices"][0]["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("LLM 响应格式异常") from exc
        if not content.strip():
            # 推理模型可能把 token 预算耗在思考上：提高上限、降低温度重试一次
            log.warning("模型返回空内容，提高 max_tokens 重试一次（model=%s）", model)
            retry_payload = dict(payload)
            retry_payload["max_tokens"] = max(payload.get("max_tokens", 4096), 4096)
            retry_payload["temperature"] = 0.1
            try:
                data = request_json("POST", url, self._headers, retry_payload)
                self._record_usage(data)
                content = data["choices"][0]["message"].get("content") or ""
            except (HTTPError, KeyError, IndexError, TypeError) as exc:
                raise LLMError("模型返回空内容") from exc
            if not content.strip():
                raise LLMError("模型返回空内容")
        return content

    def chat_json(self, messages, model=None, **kwargs) -> Any:
        return parse_json(self.chat(messages, model=model, json_mode=True, **kwargs))

    # ------------------------------------------------------------------ 离线 stub
    def _offline_chat(self, messages) -> str:
        system = "\n".join(m.get("content", "") for m in messages if m.get("role") == "system")
        user = "\n".join(m.get("content", "") for m in messages if m.get("role") == "user")
        if "提炼" in system:
            return json.dumps({"memories": self._offline_extract(system, user)}, ensure_ascii=False)
        if "校验" in system:
            return "{}"
        return self._offline_reply(system, user)

    def _offline_extract(self, system: str, user: str) -> list[dict]:
        try:
            data = json.loads(user)
        except Exception:
            data = {}
        draft = str(data.get("draft", ""))
        final = str(data.get("final_reply", ""))
        msg = str(data.get("customer_msg", ""))
        mems: list[dict] = []
        if "48 小时" in final or "48小时内" in final:
            mems.append({"type": "rule", "scope": "cs_policy", "content": "发货时效统一口径：'订单将在48小时内发出'", "confidence": 0.95, "shared": True, "example": "修正前：您的快递正在运输中；修正后：亲，订单将在48小时内发出，请留意物流更新"})
        if "24 小时" in final or "24小时内" in final:
            mems.append({"type": "rule", "scope": "cs_policy", "content": "发货时效统一口径：'订单将在24小时内发出'", "confidence": 0.95, "shared": True, "example": "修正前：48小时内发出；修正后：订单将在24小时内发出"})
        if "亲" in final:
            mems.append({"type": "preference", "scope": "cs_style", "content": "称呼用'亲'，语气亲切", "confidence": 0.9, "example": "修正前：您好，您的快递正在运输中；修正后：亲，不好意思让您久等了"})
        if "不好意思" in final or "久等" in final:
            mems.append({"type": "preference", "scope": "cs_style", "content": "先道歉安抚情绪（如'不好意思让您久等了'），再解释信息", "confidence": 0.9, "example": "修正前：请耐心等待；修正后：不好意思让您久等了，我们会尽快处理"})
        if "请耐心等待" in draft and "请耐心等待" not in final:
            mems.append({"type": "taboo", "scope": "cs_policy", "content": "禁用'请耐心等待'等敷衍话术", "confidence": 0.85, "shared": True, "example": "修正前：请耐心等待；修正后：我们会为您跟进处理"})
        if any(k in msg for k in ("投诉", "欺诈", "诈骗", "货不对板", "假货", "骗人")):
            mems.append({"type": "workflow", "scope": "cs_policy", "content": "投诉类流程：先道歉 → 查单 → 给方案 → 补偿", "confidence": 0.9, "shared": True, "example": "投诉场景：先道歉，再查单，给方案，必要时补偿"})
        asking = any(k in final for k in ("请问", "哪个方面", "描述一下", "具体是"))
        if asking and "请问" not in draft and any(k in msg for k in ("投诉", "欺诈", "诈骗", "货不对板", "假货", "骗人", "不符", "不一样")):
            mems.append({"type": "workflow", "scope": "cs_policy", "content": "商品不符/投诉场景：先道歉，再询问顾客具体问题所在（如'请问具体是哪个方面与描述不符'），最后给方案", "confidence": 0.9, "shared": True, "example": "修正前：非常抱歉，已为您核实；修正后：请问具体是哪个方面与描述不符呢？请描述一下，我们好为您核实"})
        # 通用回复模板学习：编辑中有"未被预设规则覆盖"的实质性新句子时，沉淀为该场景的模板
        new_sents = LLMClient._new_sentences(draft, final)
        uncovered = [s for s in new_sents if not any(t in LLMClient._strip_greeting(s) for t in LLMClient._COVERED_TOKENS)]
        if uncovered:
            label = LLMClient._intent_label(msg)
            body = "".join(LLMClient._strip_greeting(s) for s in uncovered)
            mems.append({"type": "workflow", "scope": "cs_policy", "content": f"顾客{label}场景：按以下模板回复", "confidence": 0.75, "shared": True, "example": "修正前：" + draft[:40] + "；修正后：" + body})
        return mems

    _BOILERPLATE = ("如需其他帮助，欢迎随时联系我们", "感谢您的理解", "祝您生活愉快", "感谢您的支持", "谢谢亲的理解")
    _COVERED_TOKENS = ("小时", "久等", "道歉", "留意物流更新", "耐心等待", "发出", "亲")

    @staticmethod
    def _style_text(text: str) -> str:
        marker = "【客服个人风格】"
        idx = text.rfind(marker)
        if idx < 0:
            return ""
        seg = text[idx + len(marker):]
        end = seg.find("【")
        if end >= 0:
            seg = seg[:end]
        lines = [ln.split("（示例：", 1)[0] for ln in seg.split("\n") if ln.strip()]
        return "\n".join(lines)

    @staticmethod
    def _strip_greeting(s: str) -> str:
        s = s.strip()
        for prefix in ("亲，", "亲,"):
            if s.startswith(prefix):
                return s[len(prefix):].lstrip()
        if s.startswith("亲"):
            return s[1:].lstrip()
        return s

    @staticmethod
    def _new_sentences(draft: str, final: str) -> list[str]:
        out = []
        for part in re.split(r"(?<=[。！？!?~～])", final or ""):
            p = part.strip()
            if not p or len(p) < 6:
                continue
            if p in (draft or "") or any(b in p for b in LLMClient._BOILERPLATE):
                continue
            out.append(p)
        return out

    @staticmethod
    def _intent_label(msg: str) -> str:
        if any(k in msg for k in ("投诉", "欺诈", "诈骗", "货不对板", "假货", "骗人", "不符", "不一样")):
            return "商品不符/投诉"
        if any(k in msg for k in ("退货", "换货")):
            return "退换货"
        if any(k in msg for k in ("急", "尽快", "催", "加急")):
            return "急件催发货"
        if any(k in msg for k in ("快递", "物流", "发货", "到哪")):
            return "物流咨询"
        return "咨询"

    @staticmethod
    def _template_text(policy_block: str, label: str) -> str:
        if not label or "模板" not in policy_block:
            return ""
        key = "顾客" + label + "场景"
        idx = policy_block.find(key)
        if idx < 0:
            return ""
        line = policy_block[idx:].split("\n", 1)[0]
        m = re.search(r"修正后：(.+?）)\s*$", line)
        return m.group(1).strip().rstrip("）") if m else ""

    def _offline_reply(self, system: str, user: str) -> str:
        customer_msg = self._find_after(system, "顾客消息：", "\n请生成回复草稿") or user
        policy_block = self._policy_text(system)
        context_block = self._context_text(system)
        all_policy_text = policy_block + "\n" + context_block
        policy_phrase = None
        if "24 小时" in all_policy_text or "24小时内" in all_policy_text:
            policy_phrase = "将在24小时内发出"
        elif "48 小时" in all_policy_text or "48小时内" in all_policy_text:
            policy_phrase = "将在48小时内发出"
        refund_policy = self._find_after(system, "退款政策：", "\n")
        exchange_policy = self._find_after(system, "换货政策：", "\n")
        after_sales_policy = self._find_after(system, "售后政策：", "\n")
        style_block = self._style_text(system)
        apology = ("先道歉" in style_block) or ("道歉安抚" in style_block) or ("不好意思" in style_block)
        call_qin = "称呼用'亲'" in style_block
        workflow = "补偿" in policy_block and "投诉" in customer_msg
        taboo_words = self._taboo_from_prompt(system)
        order_status = self._find_after(context_block, "状态：", "，")
        logistics_node = self._latest_node(context_block)
        product_name = self._find_after(context_block, "商品：", "，")
        price = self._find_after(context_block, "价格：", "元")
        color = self._find_after(context_block, "颜色：", "，")
        has_order_id = bool(re.search(r"ORD-\d+", customer_msg))
        greet_parts: list[str] = []
        body_parts: list[str] = []
        if call_qin:
            greet_parts.append("亲")
        if apology:
            greet_parts.append("不好意思让您久等了～")
        template = self._template_text(policy_block, self._intent_label(customer_msg))
        if template:
            body_parts = [template]
        elif (
            any(k in customer_msg for k in ("快递", "物流", "发货", "到哪", "多久", "什么时候到", "运单"))
            and not order_status
            and not has_order_id
        ):
            body_parts.append("麻烦您提供一下订单号，我帮您核实最新物流和发货进度。")
        elif any(k in customer_msg for k in ("投诉", "欺诈", "诈骗", "货不对板", "假货", "骗人", "不符", "不一样")):
            body_parts.append("非常抱歉给您带来不便！")
            if "询问" in policy_block:
                body_parts.append("请问具体是哪个方面与描述不符呢？方便的话请描述一下，我们好为您核实～")
            body_parts.append("我已经为您核实，")
            if order_status:
                body_parts.append(f"您的订单{order_status}。")
            if after_sales_policy:
                body_parts.append(f"售后口径是{after_sales_policy}。")
            if "历史咨询：" in context_block:
                body_parts.append("我也会参考您此前的咨询记录一起跟进。")
            if workflow:
                body_parts.append("我们会根据情况为您提供补偿方案。")
            body_parts.append("请您留下联系方式，我们会优先跟进处理。")
        elif "退货" in customer_msg or "退款" in customer_msg or "换货" in customer_msg:
            if product_name:
                body_parts.append(f"我看了下，您这单商品是{product_name}。")
            if order_status:
                body_parts.append(f"订单当前状态是{order_status}。")
            if "换货" in customer_msg and exchange_policy:
                body_parts.append(f"换货政策是{exchange_policy}。")
            elif refund_policy:
                body_parts.append(f"退款政策是{refund_policy}。")
            else:
                body_parts.append("您的订单符合相应政策。")
            body_parts.append("您可以在订单页提交申请，我们会尽快审核处理。")
        elif any(k in customer_msg for k in ("有货", "颜色", "库存", "规格", "尺寸", "型号", "商品")):
            color_txt = f"{color}款有货" if color else "现货充足"
            body_parts.append(f"该商品{color_txt}，价格{price}元，欢迎下单～")
        elif "优惠" in customer_msg or "便宜" in customer_msg or "打折" in customer_msg or "价格" in customer_msg:
            body_parts.append("目前暂无额外优惠，您可以关注店铺活动，已为您登记提醒。")
        else:
            if policy_phrase:
                body_parts.append(f"您的订单{policy_phrase}。")
            if order_status:
                body_parts.append(f"订单状态：{order_status}。")
            if order_status == "待发货":
                body_parts.append("您的订单正在处理中，请留意发货通知。")
            else:
                body_parts.append(f"目前物流{logistics_node}，请您留意物流更新。")
            if not taboo_words:
                body_parts.append("请耐心等待。")
        if not template:
            body_parts.append("如需其他帮助，欢迎随时联系我们。")
        greeting = "，".join(greet_parts)
        sep = "" if greeting.endswith("～") else "，"
        reply = (greeting + sep if greeting and body_parts else greeting) + "".join(body_parts)
        for w in taboo_words:
            reply = reply.replace(w, "我们后续会为您跟进")
        return reply

    @staticmethod
    def _policy_text(text: str) -> str:
        # 用 rfind：系统提示词里也会提到该标记，真正的记忆区块在末尾
        marker = "【团队业务口径】"
        idx = text.rfind(marker)
        if idx < 0:
            return ""
        seg = text[idx + len(marker):]
        end = seg.find("【")
        return seg[:end] if end >= 0 else seg

    @staticmethod
    def _context_text(text: str) -> str:
        marker = "【本次工单上下文】"
        idx = text.rfind(marker)
        if idx < 0:
            return ""
        seg = text[idx + len(marker):]
        end = seg.find("顾客消息：")
        return seg[:end] if end >= 0 else seg

    @staticmethod
    def _taboo_from_prompt(text: str) -> list[str]:
        marker = "【禁忌词】"
        idx = text.rfind(marker)
        if idx < 0:
            return []
        seg = text[idx + len(marker):]
        end = seg.find("【")
        if end >= 0:
            seg = seg[:end]
        return extract_quoted_words(seg)

    @staticmethod
    def _latest_node(text: str) -> str:
        idx = text.find("物流轨迹：")
        if idx < 0:
            return "运输中"
        rest = text[idx + len("物流轨迹：") :]
        end = rest.find("\n")
        if end >= 0:
            rest = rest[:end]
        nodes = [n for n in rest.split("；") if n.strip()]
        if not nodes:
            return "运输中"
        return nodes[-1].split("（")[0].strip() or "运输中"

    @staticmethod
    def _find_after(text: str, key: str, end: str) -> str:
        idx = text.find(key)
        if idx < 0:
            return ""
        rest = text[idx + len(key) :]
        end_idx = rest.find(end)
        if end_idx < 0:
            end_idx = len(rest)
        return rest[:end_idx].strip()
