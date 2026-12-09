import Minpo.Rules
import Minpo.Decide

/-!
# 一致の定理

条文を規則として書き写したもの（`Minpo/Rules.lean`）と、条文から直接書いた判定関数
（`Minpo/Decide.lean`）が、すべての事実関係で一致する。

どちらかの写しに漏れや食い違いがあれば、ここの証明が通らない。
ほかの定理の大半は、この一致を経由して判定関数の計算で証明する
（規則だけで示せる第三者保護の定理の一部は、規則から直接証明する）。

両方の写しが同じ読み違いをしていると、この一致では見つからない。
それは具体例（`MinpoTest/Cases.lean`）と個別の定理で固定し、`scripts/mutation_check.py` で確かめる。
-/

namespace Minpo

/-- 無効事由の一致：規則から無効が導かれることと、判定関数が無効と答えることは同値。 -/
theorem «無効_一致» (f : «事実») (r : «無効原因») : «無効事由» f r ↔ «無効か» f r = true := by
  constructor
  · intro h
    cases h <;> simp_all [«無効か»]
  · intro h
    cases r <;> simp [«無効か»] at h
    · exact .«第3条の2» h
    · exact .«第93条1項ただし書» h.1 h.2
    · exact .«第94条1項» h

/-- 取消事由の一致：取消しを生じさせる規定が当たり妨げる規定が当たらないことと、
判定関数が取り消せると答えることは同値。 -/
theorem «取消_一致» (f : «事実») (c : «取消原因») : «取消事由» f c ↔ «取消可能か» f c = true := by
  constructor
  · -- 規則 → 判定関数：当たった発生規定ごとに、阻却規定がどれも当たらないことから各項目の値を引き出す
    rintro ⟨h, hn⟩
    cases h with
    | «第5条2項» h1 h2 =>
        have a : f.«単に権利を得る» = false :=
          Bool.eq_false_iff.mpr fun hx => hn (.«第5条1項ただし書» h1 hx)
        have b : f.«処分を許された財産» = false :=
          Bool.eq_false_iff.mpr fun hx => hn (.«第5条3項» h1 hx)
        have c : f.«許された営業» = false :=
          Bool.eq_false_iff.mpr fun hx => hn (.«第6条1項» h1 hx)
        have d : f.«詐術» = false :=
          Bool.eq_false_iff.mpr fun hx => hn (.«第21条» (by simp [h1]) hx)
        simp [«取消可能か», h1, h2, a, b, c, d]
    | «第9条本文» h1 =>
        have a : f.«日常生活行為» = false :=
          Bool.eq_false_iff.mpr fun hx => hn (.«第9条ただし書» h1 hx)
        have d : f.«詐術» = false :=
          Bool.eq_false_iff.mpr fun hx => hn (.«第21条» (by simp [h1]) hx)
        simp [«取消可能か», h1, a, d]
    | «第13条4項» h1 h2 h3 =>
        have a : f.«日常生活行為» = false :=
          Bool.eq_false_iff.mpr fun hx => hn (.«第13条ただし書» h1 hx)
        have d : f.«詐術» = false :=
          Bool.eq_false_iff.mpr fun hx => hn (.«第21条» (by simp [h1]) hx)
        simp [«取消可能か», h1, h2, h3, a, d]
    | «第17条4項» h1 h2 h3 =>
        have a : f.«日常生活行為» = false :=
          Bool.eq_false_iff.mpr fun hx => hn (.«第17条1項ただし書» h1 hx)
        have d : f.«詐術» = false :=
          Bool.eq_false_iff.mpr fun hx => hn (.«第21条» (by simp [h1]) hx)
        simp [«取消可能か», h1, h2, h3, a, d]
    | «第95条1項1号» h1 h2 =>
        have a : (!f.«表意者重過失» || f.«相手方が錯誤につき悪意重過失» || f.«共通錯誤») = true := by
          cases hx : f.«表意者重過失» <;> cases hy : f.«相手方が錯誤につき悪意重過失» <;>
            cases hz : f.«共通錯誤» <;> first | rfl | exact absurd (.«第95条3項» hx hy hz) hn
        simp [«取消可能か», h1, h2, a]
    | «第95条1項2号» h1 h2 h3 =>
        have a : (!f.«表意者重過失» || f.«相手方が錯誤につき悪意重過失» || f.«共通錯誤») = true := by
          cases hx : f.«表意者重過失» <;> cases hy : f.«相手方が錯誤につき悪意重過失» <;>
            cases hz : f.«共通錯誤» <;> first | rfl | exact absurd (.«第95条3項» hx hy hz) hn
        simp [«取消可能か», h1, h2, h3, a]
    | «第96条1項詐欺» h1 => simp [«取消可能か», h1]
    | «第96条1項強迫» h1 => simp [«取消可能か», h1]
    | «第96条2項» h1 h2 => simp [«取消可能か», h1, h2]
  · -- 判定関数 → 規則：原因と類型で場合分けし、当たる発生規定を示して、阻却規定をすべて退ける
    intro h
    cases c with
    | «制限行為能力» =>
        simp only [«取消可能か», Bool.and_eq_true, Bool.not_eq_true'] at h
        obtain ⟨hs, h⟩ := h
        cases hc : f.«能力» <;> rw [hc] at h <;> simp at h
        · obtain ⟨⟨⟨h1, h2⟩, h3⟩, h4⟩ := h
          refine ⟨.«第5条2項» hc h1, ?_⟩
          intro hb
          cases hb <;> simp_all
        · refine ⟨.«第9条本文» hc, ?_⟩
          intro hb
          cases hb <;> simp_all
        · obtain ⟨⟨h1, h2⟩, h3⟩ := h
          refine ⟨.«第13条4項» hc h1 h2, ?_⟩
          intro hb
          cases hb <;> simp_all
        · obtain ⟨⟨h1, h2⟩, h3⟩ := h
          refine ⟨.«第17条4項» hc h1 h2, ?_⟩
          intro hb
          cases hb <;> simp_all
    | «錯誤» =>
        simp only [«取消可能か», Bool.and_eq_true] at h
        obtain ⟨⟨h1, h2⟩, h3⟩ := h
        have hn : ¬ «取消阻却» f .«錯誤» := by
          intro hb
          cases hb
          simp_all
        cases he : f.«錯誤» <;> rw [he] at h2 <;> simp at h2
        · exact ⟨.«第95条1項1号» he h1, hn⟩
        · exact ⟨.«第95条1項2号» he h1 h2, hn⟩
    | «詐欺» =>
        simp only [«取消可能か»] at h
        have hn : ¬ «取消阻却» f .«詐欺» := by
          intro hb
          cases hb
        cases hd : f.«詐欺» <;> rw [hd] at h <;> simp at h
        · exact ⟨.«第96条1項詐欺» hd, hn⟩
        · exact ⟨.«第96条2項» hd h, hn⟩
    | «強迫» =>
        simp [«取消可能か»] at h
        exact ⟨.«第96条1項強迫» h, by intro hb; cases hb⟩

/-- 第三者保護の一致：規則から対抗できないことが導かれることと、
判定関数が対抗できないと答えることは同値。 -/
theorem «対抗不可_一致» (f : «事実») (x : «原因») (t : «第三者») :
    «対抗不可» f x t ↔ «対抗不可か» f x t = true := by
  constructor
  · intro h
    cases h with
    | «第93条2項» h1 h2 => simp [«対抗不可か», («無効_一致» f _).mp h1, h2]
    | «第94条2項» h1 h2 => simp [«対抗不可か», («無効_一致» f _).mp h1, h2]
    | «第95条4項» h1 h2 h3 => simp [«対抗不可か», («取消_一致» f _).mp h1, h2, h3]
    | «第96条3項» h1 h2 h3 => simp [«対抗不可か», («取消_一致» f _).mp h1, h2, h3]
  · intro h
    rcases x with r | c
    · cases r <;> simp [«対抗不可か»] at h
      · exact .«第93条2項» ((«無効_一致» f _).mpr h.1) h.2
      · exact .«第94条2項» ((«無効_一致» f _).mpr h.1) h.2
    · cases c <;> simp [«対抗不可か»] at h
      · exact .«第95条4項» ((«取消_一致» f _).mpr h.1.1) h.1.2 h.2
      · exact .«第96条3項» ((«取消_一致» f _).mpr h.1.1) h.1.2 h.2

end Minpo
