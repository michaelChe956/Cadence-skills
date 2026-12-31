# Proposal

## Why

现行规则对每项任务统一要求流程前置，查询一个参数也会触发。用户只想得到答案时应直接回答。

## What Changes

按[问答免工作流设计](../../../../cadence/designs/2026-12-31_方案设计_问答免工作流_v1.0.md)的 Q1–Q3 调整触发条件。保留专项取证、知识库选择和实际委托的要求。不增加运行机制，不改变客户端启动方式。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `progressive-context-routing`：按用户需要的结果决定是否走流程。
- `routing-conformance`：概念和项目问答不要求调用通用 Skill。
- `pi-agent-support`：回执条件与项目入口一致。
- `managed-rule-lifecycle`：兼容已安装的受管规则。

## Impact

影响规则分发与其安装验收。已有项目通过原规则配置方式更新。
