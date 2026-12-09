import Minpo
open Minpo

/-! # 具体例のテスト

`{}` は、完全な行為能力者による瑕疵のない行為を表す。各例は、関係する項目だけを上書きする。 -/

/-! ## 型の基本 -/

example : ({} : «事実»).«能力» = .«行為能力者» := by decide
example : ({ «能力» := .«未成年者» } : «事実») ≠ {} := by decide
example : «取消原因».«全部».length = 4 := by decide
