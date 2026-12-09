import Minpo
open Minpo

/-!
# 公理の検査

主要な定理が依存する公理を固定する。許すのは Lean の標準的な公理
（`propext`、`Quot.sound`、`Classical.choice`）だけ。
`sorryAx`（未証明の穴）や `Lean.ofReduceBool`（コンパイル済みコードの評価結果を信頼する公理）が
現れたら、期待値ではなく証明を直す。
-/

/-- info: 'Minpo.«無効_一致»' depends on axioms: [propext] -/
#guard_msgs in #print axioms «無効_一致»

/-- info: 'Minpo.«取消_一致»' depends on axioms: [propext] -/
#guard_msgs in #print axioms «取消_一致»

/-- info: 'Minpo.«対抗不可_一致»' depends on axioms: [propext] -/
#guard_msgs in #print axioms «対抗不可_一致»

/-- info: 'Minpo.«有効_iff»' depends on axioms: [propext, Quot.sound] -/
#guard_msgs in #print axioms «有効_iff»

/-- info: 'Minpo.«第121条»' depends on axioms: [propext] -/
#guard_msgs in #print axioms «第121条»

/-- info: 'Minpo.«保護基準の包含»' does not depend on any axioms -/
#guard_msgs in #print axioms «保護基準の包含»
