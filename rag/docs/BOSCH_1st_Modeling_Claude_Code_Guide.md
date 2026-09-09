# BOSCH Etch Depth 1차 모델링 구현 가이드
## Claude Code용 작업 지시서

## 0. 목적

이 문서는 기존 팀원이 작성한 최신 노트북:

- `00_문제정의와_강한_Baseline_초보자용(1).ipynb`
- `01_Cycle_Phase_Feature_Engineering_초보자용(1).ipynb`

을 **먼저 읽고 구조를 이해한 뒤**, 기존 Cycle/Phase/QC 파이프라인을 최대한 재사용하여
1차 Etch Depth 예측 모델까지 확장하기 위한 구현 가이드이다.

이번 1차 실험의 목적은 복잡한 모델을 만드는 것이 아니라 다음을 확인하는 것이다.

> **Gas 기반 Cycle/Phase 구간에서 추출한 OES steady feature와 cycle-level drift feature가 Etch Depth 예측에 추가적인 정보를 제공하는가?**

---

# 1. 가장 중요한 원칙

## 1.1 기존 Cycle/Phase 구간은 재계산하지 않는다

기존 팀원 파일에서 이미 Gas 신호를 기준으로:

```text
Cycle
├─ Etch
│  ├─ Head
│  ├─ Steady
│  └─ Tail
└─ Passivation
   ├─ Head
   ├─ Steady
   └─ Tail
```

구간이 정의되어 있다면 이를 그대로 사용한다.

새로운 clustering, k-means, OES 기반 segmentation 등을 추가하지 않는다.

이 프로젝트에서 역할은 다음과 같이 구분한다.

```text
Gas / Process
→ Cycle / Phase의 시간 경계를 정의

OES
→ 이미 나뉜 Phase 내부에서 실제 plasma intensity의 변화를 측정
```

즉 OES는 Phase를 다시 나누기 위한 데이터가 아니다.

---

## 1.2 QC 결과도 그대로 재사용한다

기존 파일에서 존재하는 아래 정보가 있으면 재사용한다.

- `phase_qc`
- `cycle_qc`
- `wafer_qc`
- `bad_phase`
- `bad_cycle`
- `bad_wafer`
- `review_wafer`
- OES coverage / gap 관련 flag
- primary / clean population

Target을 보고 QC 조건을 바꾸지 않는다.

---

## 1.3 처음부터 복잡한 Feature를 추가하지 않는다

1차 모델에서는 아래 정도만 사용한다.

### OES Phase-level 기본 Feature

각 wavelength × phase × cycle의 **steady 구간**에서:

```text
mean
std
slope
median       # 선택
q10 / q90   # 선택
```

을 계산한다.

`max`, `min`은 순간 spike에 민감하므로 우선순위를 낮춘다.

1차 모델에서는 다음 세 개가 핵심이다.

```text
mean
std
slope
```

---

# 2. 사용할 OES wavelength

기존 `01_Cycle_Phase_Feature_Engineering`에서 이미 선택/검증한 wavelength를 우선 사용한다.

예:

```text
515 nm 계열
684 nm 계열
```

실제 detector channel 값이:

```text
515.140 nm
684.387 nm
```

처럼 잡혀 있다면 기존 코드에서 사용한 실제 channel을 그대로 재사용한다.

중요:

- nominal wavelength를 새로 nearest search하여 구조를 바꾸지 않는다.
- 기존 파일의 `fixed_peak`, `band_area_5ch` 구현이 있다면 모두 보존한다.
- 1차 실험에서는 최소한 `fixed_peak` 기반 feature로 모델을 만들고,
  가능하면 `band_area_5ch`도 별도 feature set으로 만들어 비교한다.

---

# 3. 1차 Feature Engineering

## 3.1 Cycle × Phase 단위 Feature

한 Cycle에서 예를 들어 515 nm Etch steady 구간이면:

```text
cycle_id
phase = etch

oes_515_etch_steady_mean
oes_515_etch_steady_std
oes_515_etch_steady_slope
```

684 nm도 동일하게 생성한다.

Passivation도 별도로 생성한다.

예시:

```text
oes_515_etch_steady_mean
oes_515_etch_steady_std
oes_515_etch_steady_slope

oes_515_pass_steady_mean
oes_515_pass_steady_std
oes_515_pass_steady_slope

oes_684_etch_steady_mean
oes_684_etch_steady_std
oes_684_etch_steady_slope

oes_684_pass_steady_mean
oes_684_pass_steady_std
oes_684_pass_steady_slope
```

---

## 3.2 `slope` 정의

한 steady 구간 안에서:

```text
x = phase 내부 상대시간
y = OES intensity
```

에 대해 1차 선형회귀 기울기를 계산한다.

예:

```python
slope = np.polyfit(relative_time, intensity, 1)[0]
```

steady sample 수가 너무 적으면 NaN으로 둔다.

억지로 0으로 채우지 않는다.

---

# 4. Cycle → Wafer Aggregation

Etch Depth는 Wafer 단위 target이므로
Cycle 하나를 ML sample로 사용하지 않는다.

최종적으로 **Wafer 1개 = 데이터 1행**이 되어야 한다.

---

## 4.1 각 Cycle-level Feature를 Wafer 수준으로 요약

예를 들어:

```text
oes_684_etch_steady_mean
```

이 Cycle 1~100에 존재한다면 다음을 만든다.

```text
oes_684_etch_steady_mean__mean
oes_684_etch_steady_mean__std
oes_684_etch_steady_mean__early_mean
oes_684_etch_steady_mean__late_mean
oes_684_etch_steady_mean__late_minus_early
oes_684_etch_steady_mean__cycle_slope
```

---

## 4.2 반드시 포함할 Drift Feature

이번 프로젝트에서 매우 중요한 부분이다.

각 Cycle feature에 대해 최소한:

```text
early_mean
late_mean
late_minus_early
cycle_slope
```

을 남긴다.

### 추천 정의

```text
early_mean
= 처음 10개 정상 Cycle 평균

late_mean
= 마지막 10개 정상 Cycle 평균

late_minus_early
= late_mean - early_mean
```

그리고:

```text
cycle_slope
```

는:

```text
x = cycle_id
y = cycle feature
```

의 회귀 기울기이다.

Cycle 수가 충분하지 않은 Wafer에서는 계산하지 않거나 NaN으로 둔다.

---

# 5. Process Feature

기존 `01` 파일에서 Process feature가 이미 생성되어 있다면 그대로 재사용한다.

예:

```text
Pressure
RF Power
DC Bias
Temperature
Gas 관련 통계
```

각 feature도 기존 구조대로:

```text
mean
std
slope
early / late
```

가 생성되어 있다면 그대로 사용한다.

이번 작업에서는 Process feature extraction을 처음부터 다시 작성하지 않는다.

---

# 6. 최종 Wafer Feature Table

최종 데이터프레임은 반드시:

```text
1 row = 1 Wafer
```

구조로 만든다.

예:

| wafer_key | lot_number | wafer_number | conditioning | pressure_mean | oes_515_etch_mean | oes_515_cycle_slope | oes_684_pass_mean | oes_684_late_minus_early | etch_depth |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|

최소 포함:

### ID / Group
```text
wafer_key
lot_number
wafer_number
conditioning 관련 column
```

### Process
```text
기존 Process feature
```

### OES Basic
```text
steady mean
steady std
steady slope
```

### OES Drift
```text
early_mean
late_mean
late_minus_early
cycle_slope
```

### Target
```text
Etch Depth
```

---

# 7. Target 정의

1차 모델에서는 **Wafer 단위 평균 Etch Depth**를 target으로 사용한다.

기존 팀원 baseline 또는 wafer quality 파일에서 정의한 target을 우선 재사용한다.

예:

```text
si_etch_mean
```

또는 동일 의미의 기존 column.

새롭게 다른 target 정의를 만들지 않는다.

89-point spatial profile 전체 예측은 이번 1차 실험 범위에서 제외한다.

---

# 8. Population

기존 파일에서 population이 이미:

```text
primary ≈ 83
clean ≈ 41
```

등으로 나누어져 있다면 그대로 사용한다.

1차 모델은 가능하면 두 번 돌린다.

```text
A. Primary population
B. Clean population
```

목적:

> QC가 덜 엄격한 전체 usable wafer에서 보인 결과가 clean subset에서도 유지되는가?

단, 실제 숫자와 flag 명은 반드시 최신 노트북의 정의를 읽고 따른다.

---

# 9. 전처리

## 9.1 ID / Target / Group Column 분리

X에 다음을 넣지 않는다.

```text
wafer_key
lot_number        # group용
target
QC label
```

`wafer_number`는 모델 실험 목적에 따라 feature로 사용할 수 있으나
Strong Baseline에서 wafer order가 이미 중요한 feature라면 별도 실험군으로 구분하는 것을 권장한다.

---

## 9.2 결측치

Train set에서만 통계량을 계산한다.

기본:

```text
SimpleImputer(strategy="median")
```

Test Lot의 값을 사용하여 median을 계산하지 않는다.

---

## 9.3 Scaling

### Ridge / Linear model

반드시:

```text
StandardScaler
```

사용.

### RandomForest / XGBoost

Scaling은 필수 아님.

---

## 9.4 PCA

**이번 1차 모델에서는 PCA를 사용하지 않는다.**

이유:

현재는 3648개 전체 spectrum을 그대로 넣는 것이 아니라
선택한 wavelength에서 도메인 기반 feature를 추출하기 때문이다.

PCA는 추후 다음 실험에만 사용한다.

```text
전체 OES Spectrum
        ↓
PCA
        ↓
PCA Feature Model
```

그리고 Domain OES Feature 모델과 비교한다.

---

# 10. Train / Test Split

## 절대 하지 말 것

```text
random train_test_split
```

같은 Lot의 Wafer가 Train/Test에 동시에 섞이면 leakage 위험이 있다.

---

## 10.1 1차 권장 방식

```text
Leave-One-Lot-Out
```

예:

```text
Fold 1
Train = Lot 2~N
Test  = Lot 1

Fold 2
Train = Lot 1,3~N
Test  = Lot 2

...
```

`sklearn.model_selection.LeaveOneGroupOut` 사용 가능.

```text
groups = lot_number
```

---

# 11. 1차 Model Set

모델 종류를 많이 늘리지 않는다.

우선:

```text
Ridge
RandomForestRegressor
XGBoostRegressor   # 환경이 준비되어 있다면
```

정도만 사용한다.

목적은 모델 알고리즘 경쟁이 아니다.

> **어떤 Feature Set이 추가적인 예측력을 주는가?**

가 핵심이다.

---

# 12. 반드시 비교할 Feature Set

## M0 — 기존 Strong Baseline

가능하면 `00` 파일에서 계산한 성능을 그대로 표에 포함한다.

---

## M1 — Process Only

```text
X = Process feature
Y = Etch Depth
```

---

## M2 — OES Only

```text
X =
515 / 684
× Etch / Passivation
× steady mean / std / slope
+ drift feature
```

목적:

> OES 정보만으로 Etch Depth를 어느 정도 설명할 수 있는가?

---

## M3 — Process + OES Basic

```text
Process
+
OES steady mean/std/slope
```

Drift feature는 제외한다.

---

## M4 — Process + OES Basic + Drift

```text
Process
+
OES steady mean/std/slope
+
early_mean
late_mean
late_minus_early
cycle_slope
```

이번 1차 실험에서 가장 중요한 비교이다.

```text
M3 vs M4
```

를 통해:

> **Cycle 내부 drift 정보를 넣었을 때 새로운 Lot의 Etch Depth 예측력이 개선되는가?**

를 확인한다.

---

# 13. 평가 Metric

각 Fold에 대해 최소:

```text
MAE
RMSE
R²
```

를 계산한다.

최종적으로:

```text
전체 OOF prediction
```

을 모아서 전체 성능도 계산한다.

또한 Lot별 성능 편차를 표로 남긴다.

---

# 14. 출력해야 할 결과

Claude Code는 아래 산출물을 명확하게 생성한다.

## 14.1 Feature Table

예:

```text
outputs/wafer_feature_table_primary.csv
outputs/wafer_feature_table_clean.csv
```

---

## 14.2 Model Comparison Table

예:

| Feature Set | Model | MAE | RMSE | R² |
|---|---|---:|---:|---:|
| Process | Ridge | ... | ... | ... |
| OES | Ridge | ... | ... | ... |
| Process+OES | Ridge | ... | ... | ... |
| Process+OES+Drift | Ridge | ... | ... | ... |

---

## 14.3 Lot별 성능

| Test Lot | n | MAE | RMSE | R² |
|---|---:|---:|---:|---:|

---

## 14.4 Actual vs Predicted Plot

전체 OOF 기준:

```text
Actual Etch Depth
vs
Predicted Etch Depth
```

scatter plot을 만든다.

---

## 14.5 Feature 수 / 결측률

Feature Set별:

```text
n_features
missing rate
removed features
```

를 출력한다.

---

# 15. Feature Importance / SHAP

1차 모델 성능이 어느 정도 확인된 뒤 수행한다.

처음부터 SHAP을 메인으로 구현할 필요는 없다.

RandomForest / XGBoost 중 최종 선택 모델에 대해:

```text
Feature Importance
또는
SHAP
```

을 사용한다.

주의:

> Feature importance가 높다고 인과관계가 증명되는 것은 아니다.

안전한 표현:

```text
해당 feature가 모델의 Etch Depth 예측에 높은 기여도를 보였다.
```

---

# 16. 상관관계가 약했던 것에 대한 처리

기존 EDA에서 단일 OES feature와 Etch Depth 사이에
강한 Pearson/Spearman 상관이 발견되지 않았다고 해서 feature를 제거하지 않는다.

가능한 이유:

```text
Etch Depth
← Pressure
← RF
← Conditioning
← Wafer order
← OES plasma state
← Cycle drift
...
```

처럼 다변량 구조일 수 있기 때문이다.

따라서 이번 모델링의 핵심 질문은:

> **개별 상관은 약하더라도, Process와 OES/Drift를 함께 넣었을 때 새로운 Lot의 예측력이 개선되는가?**

이다.

---

# 17. 해석 기준

예를 들어:

```text
M1 Process Only             R² = 0.55
M3 Process + OES Basic      R² = 0.61
M4 Process + OES + Drift    R² = 0.69
```

가 나온다면 다음과 같이 해석할 수 있다.

> 공정 센서만으로 설명되지 않는 plasma 상태 정보가 OES feature에 포함되어 있으며, 특히 Cycle-to-Cycle 변화량을 표현한 drift feature가 Etch Depth 예측에 추가적인 정보를 제공하였다.

반대로:

```text
M1 = 0.60
M3 = 0.59
M4 = 0.58
```

이라면:

> 현재 선택한 515/684 nm steady/drift feature는 Process 변수 대비 추가적인 예측 정보를 제공하지 못했다.

라고 결론 내린다.

성능이 좋지 않다고 임의로 feature를 계속 추가해 결과를 맞추지 않는다.

---

# 18. 이번 단계에서 하지 않을 것

다음은 1차 모델 결과를 확인한 뒤 필요할 때만 한다.

```text
PCA / fPCA
DWT
k-means
DMD
LSTM
ANN
전체 3648 wavelength 직접 입력
Transition lag 정밀 추정
Decay constant fitting
```

현재 목적은:

```text
기존 Gas Cycle/Phase 구조
        ↓
해석 가능한 OES steady feature
        ↓
Cycle drift feature
        ↓
Wafer Feature Table
        ↓
Lot 단위 Etch Depth 예측
```

이라는 최소 파이프라인을 먼저 검증하는 것이다.

---

# 19. 구현 순서

Claude Code는 아래 순서로 작업한다.

## Step 1
최신 `01_Cycle_Phase_Feature_Engineering...ipynb` 전체를 읽는다.

확인:

```text
입력 파일
Cycle/Phase table
QC flag
steady_start / steady_end
OES wavelength extraction
Process feature
wafer key
lot mapping
existing output dataframe
```

## Step 2
기존 코드 중 재사용 가능한 함수와 dataframe을 식별한다.

새로 구현하기 전에 반드시 기존 구조를 활용한다.

## Step 3
OES steady:

```text
mean
std
slope
```

가 Cycle × Phase × wavelength 단위로 존재하는지 확인한다.

없으면 추가한다.

## Step 4
Cycle → Wafer aggregation에서:

```text
mean
std
early_mean
late_mean
late_minus_early
cycle_slope
```

를 생성한다.

## Step 5
Process feature와 merge한다.

## Step 6
Etch Depth target과 merge한다.

## Step 7
Primary / Clean table을 각각 저장한다.

## Step 8
Leave-One-Lot-Out 모델링을 구현한다.

## Step 9
M1/M2/M3/M4 Feature Set을 동일한 CV 조건에서 비교한다.

## Step 10
Metric table과 plot을 저장하고 해석 가능한 결과 요약을 notebook markdown에 작성한다.

---

# 20. 코드 작성 시 중요한 규칙

1. **기존 팀원 코드를 삭제하거나 대규모 리팩터링하지 않는다.**
2. 기존 출력 dataframe 이름과 구조를 가능한 유지한다.
3. 새로운 코드에는 Markdown 설명을 충분히 작성한다.
4. 각 단계마다 `shape`, `n_wafer`, `n_feature`, `missing rate`를 출력한다.
5. 데이터 누수가 없는지 각 단계에서 명시적으로 확인한다.
6. Test Lot 정보를 사용해 feature selection, imputation, scaling을 수행하지 않는다.
7. 모델 결과가 나쁘더라도 오류로 취급하지 않는다.
8. 임의의 PCA, smoothing, outlier 제거를 추가하지 않는다.
9. QC 제외 기준은 target을 보기 전에 정의된 기존 기준을 따른다.
10. 모든 주요 intermediate dataframe은 CSV로 저장 가능하게 한다.

---

# 최종 목표

이번 1차 구현의 최종 질문은 다음 두 가지다.

### 질문 1

> Gas 기반 Cycle/Phase의 steady 구간에서 만든 OES feature가 Etch Depth 예측에 실제로 도움이 되는가?

### 질문 2

> OES의 단순 평균 수준뿐 아니라 Cycle-to-Cycle drift(`early/late`, `cycle_slope`)를 추가했을 때 새로운 Lot에 대한 Etch Depth 예측 성능이 개선되는가?

이 두 질문에 답할 수 있는 최소하고 해석 가능한 실험 파이프라인을 우선 완성한다.
