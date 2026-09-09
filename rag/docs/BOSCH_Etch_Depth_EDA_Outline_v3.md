# BOSCH Plasma Etching — Etch Depth Prediction

## 0. 프로젝트 개요

### 목표
본 프로젝트의 목표는 **BOSCH Deep Silicon Etching 공정 데이터**를 이용하여  
공정 중 수집된 **Process Parameter + Optical Emission Spectroscopy(OES)** 정보로  
최종 **Si Etch Depth**를 예측하는 머신러닝 모델을 구축하는 것이다.

단순히 예측 성능만 높이는 것이 아니라,

1. 웨이퍼별 Etch Depth 분포 확인
2. Lot / Wafer / Conditioning 조건에 따른 차이 확인
3. 웨이퍼 내 위치에 따른 공간적 비균일성 확인
4. Process Parameter와 Etch Depth의 관계 탐색
5. OES 신호와 Etch Depth의 관계 탐색
6. 이후 모델링에 사용할 Feature Engineering 방향 결정

을 주요 분석 목표로 한다.

---

## 1. 데이터셋 개요

본 데이터셋은 BOSCH Plasma Etching 공정에서 수집된 멀티모달 데이터로 구성된다.

### BOSCH 공정 조건
- 장비: **SPTS Omega i2L DSi Rapier**
- Etching gas: **SF6**
- Passivation gas: **C4F8**
- Ignition: **1 sec**
- BOSCH cycle: **100 cycles**
  - SF6 etch phase: **4.5 sec**
  - C4F8 passivation phase: **1.5 sec**
- Wafer: **200 mm Si wafer**
- 각 Lot: 기본적으로 **10 wafers**

### Conditioning 조건
Chamber state와 conditioning effect를 확인하기 위해 다음 조건이 사용되었다.

- Conditioning 대상
  - Chuck
  - Si wafer
  - SiO2 wafer

- Conditioning 반복 횟수
  - 1회
  - 3회
  - 9회

따라서 이후 EDA에서는 **Lot / Wafer order / Conditioning material / Conditioning count**가
Etch Depth에 영향을 주는지 우선적으로 확인한다.

---

## 2. 데이터 구성

### 2.1 Measurement Data

Etch 결과를 나타내는 데이터이며 본 프로젝트의 **Target(y)** 후보가 포함된다.

주요 파일

- `Si Oxide etch 9 points.csv`
- `Si Oxide etch 89 points.csv`
- `Lot status.xlsx`

Etch Depth는 wafer의 여러 위치에서 측정된다.

#### 9-point measurement
웨이퍼의 9개 위치에서 측정된 데이터.

#### 89-point measurement
웨이퍼의 89개 위치에서 측정된 데이터.

89-point 데이터의 경우 일부 oxide thickness 측정값에 NaN이 존재하며,
데이터셋에서는 **Inverse Distance Weighting (IDW)** 방식으로 보간된 값이 포함될 수 있다.

---

### 2.2 Process Parameter Data

파일

- `Process data.nc`
- `Dictionary process.nc`

공정 중 다음과 같은 센서 데이터가 연속적으로 수집된다.

예시

- Gas Flow
- Pressure
- Temperature
- RF / Power 관련 값

Sampling Rate

- **5 Hz**

각 wafer가 별도의 group으로 저장되어 있다.

---

### 2.3 Optical Emission Spectroscopy (OES)

파일

- `Day_YYYY_MM_DD.nc`
- `Dictionary OES.nc`

OES 데이터는 plasma 상태를 나타내는 spectral signal이다.

- Spectral channels: **3648**
- Wavelength range: **185.89 ~ 883.97 nm**

각 시점마다 3648개의 wavelength intensity가 기록된다.

주의할 점:

- OES에는 irregular / missing samples가 존재할 수 있음
- 실제 timestamp를 기준으로 Process Data와 정렬해야 함
- 그대로 모델에 입력하기에는 차원이 매우 크므로 feature extraction이 필요함

---

#

---

# 3. 분석 관점 재정의: 3개의 시간/순서 축

본 프로젝트에서는 데이터를 단순히 `1 Wafer = 1 Sample`로만 보는 것으로는 충분하지 않다.

Etch Depth는 최종적으로 wafer 단위에서 측정되지만,
그 결과는 공정이 진행되는 동안 누적된 상태 변화의 결과이므로 다음 세 가지 순서 축을 함께 봐야 한다.

## 3.1 Within-Wafer: BOSCH Cycle 1 → 100

각 wafer는 약 100개의 BOSCH cycle을 거친다.

```text
Wafer 1
Cycle 1 → Cycle 2 → ... → Cycle 100
```

각 cycle은 기본적으로

```text
SF6 Etch       : 4.5 sec
C4F8 Passivate : 1.5 sec
```

구조를 가진다.

따라서 한 wafer 내부에서도 다음 변화가 존재할 수 있다.

- cycle별 plasma 상태 변화
- cycle별 pressure / power / gas response 변화
- OES intensity 변화
- 초기 cycle과 후반 cycle의 drift
- cycle-to-cycle variability

즉, 단순 평균만 사용하는 것보다

```text
Cycle 1 → 100의 변화 추이
```

를 feature로 표현하는 것이 중요하다.

후보 feature

```text
cycle_mean
cycle_std
cycle_slope
early_cycle_mean
middle_cycle_mean
late_cycle_mean
late - early difference
cycle-to-cycle variation
```

---

## 3.2 Within-Lot: Wafer 1 → 10

README에 따르면 각 processing lot은 기본적으로 10개의 wafer가
중간 cleaning 없이 순차적으로 처리된다.

```text
Lot
 ├─ Wafer 1
 ├─ Wafer 2
 ├─ ...
 └─ Wafer 10
```

따라서 wafer processing order에 따라 chamber state가 변화할 가능성이 있다.

확인할 핵심 질문

> 같은 Lot에서 Wafer 1 → Wafer 10으로 진행될수록 Etch Depth와 plasma/process 상태가 어떻게 변하는가?

분석할 변수

```text
wafer_order = 1 ~ 10
```

시각화 후보

- wafer order vs mean etch depth
- wafer order vs etch depth std
- wafer order vs 주요 process feature
- wafer order vs 주요 OES feature
- lot별 trajectory overlay

이 축은 chamber drift와 lot 내부 공정 안정성을 이해하는 핵심 분석이다.

---

## 3.3 Between-Lot / Between-Day 변화

실험은 여러 날짜에 걸쳐 수행되며,
OES 데이터도 날짜별 `.nc` 파일로 저장된다.

```text
Day / Lot 1
Day / Lot 2
...
```

각 날짜 또는 lot은 conditioning 조건과 chamber history가 다를 수 있다.

따라서 다음 질문을 확인해야 한다.

> 날짜가 달라졌을 때 동일한 wafer order와 cycle 조건에서도 Etch Depth 분포와 process/OES 상태가 달라지는가?

분석 후보

- Day별 Etch Depth distribution
- Day별 wafer 1 → 10 trajectory
- Day별 process feature distribution
- Day별 OES feature distribution
- Day × wafer order interaction

주의:

`README`만으로는 실험 날짜가 정확히 몇 개인지 확정할 수 없다.
실제 Day 개수는 `Lot status.xlsx`와 OES 파일 목록을 기준으로 확인한다.

---

# 4. 최종 데이터 계층 구조

본 프로젝트의 데이터 구조는 다음과 같이 이해한다.

```text
Experiment Day / Lot
        ↓
Wafer Order (1 ~ 10)
        ↓
Wafer
        ↓
BOSCH Cycle (1 ~ 100)
        ↓
Etch / Passivation Phase
        ↓
Process Signal + OES Signal
        ↓
Final Wafer Etch Depth
```

즉, Etch Depth 예측은 단순 tabular regression이 아니라

```text
Hierarchical + Temporal Process Modeling
```

문제로 볼 수 있다.

---

# 5. 초기 예측 문제 정의

## 5.1 첫 번째 Target

초기 baseline에서는 wafer-level prediction을 사용한다.

```text
Input
=
Cycle-level Process/OES features
+
Wafer Order
+
Lot / Day information
+
Conditioning information

Target
=
Wafer Mean Si Etch Depth
```

즉,

```text
100 cycles
   ↓
Wafer representation
   ↓
Etch Depth
```

구조이다.

이 단계에서는 각 cycle의 raw sequence를 바로 딥러닝 모델에 넣기보다,
먼저 시각화를 통해 cycle 변화 특성을 이해한 뒤
요약 feature를 설계한다.

---

## 5.2 이후 확장

추후에는 다음 방식으로 확장할 수 있다.

### Sequence Modeling

```text
Cycle 1
Cycle 2
...
Cycle 100
   ↓
LSTM / Transformer / Temporal Model
   ↓
Etch Depth
```

### Spatial Prediction

```text
Wafer Process Representation
+
X, Y, Radial Position
   ↓
Point-wise Etch Depth
```

하지만 현재 단계에서는 복잡한 모델보다
EDA를 통해 데이터 구조와 실제 trend를 확인하는 것을 우선한다.

---

# 6. EDA Notebook 진행 원칙

이번 분석은 한 번에 전체 코드를 작성하지 않는다.

각 단계에서

```text
1. 하나의 질문 정의
2. 하나의 Jupyter Cell 실행
3. 출력 확인
4. 시각화 해석
5. 다음 분석 결정
```

순서로 진행한다.

즉,

```text
코드 작성
   ↓
출력 확인
   ↓
공정적 해석
   ↓
가설 수정
   ↓
다음 Cell
```

방식으로 진행한다.

모델링을 먼저 결정한 뒤 데이터를 끼워 맞추지 않고,
실제 데이터 시각화 결과를 바탕으로 feature engineering과 모델 구조를 결정한다.

---

# 7. EDA 전체 순서

## Phase 1 — 데이터 구조 확인

### Step 1
Measurement CSV 구조 확인

### Step 2
Lot status 구조 확인

### Step 3
실제 Day / Lot / Wafer 개수 확인

### Step 4
Process `.nc` group 구조 확인

### Step 5
OES `.nc` group 구조 확인

---

## Phase 2 — Target: Etch Depth 이해

### Step 6
전체 Etch Depth distribution

### Step 7
Wafer별 Mean / STD / Range

### Step 8
Wafer spatial map

### Step 9
Radial position vs Etch Depth

---

## Phase 3 — Wafer 1 → 10 Drift 확인

### Step 10
Lot별 wafer order vs Etch Depth

### Step 11
여러 Lot의 wafer trajectory 비교

### Step 12
Conditioning 조건별 trajectory 비교

---

## Phase 4 — Cycle 1 → 100 구조 확인

### Step 13
대표 wafer의 process time-series

### Step 14
BOSCH cycle segmentation 확인

### Step 15
Cycle별 process feature 변화

### Step 16
Cycle 1 → 100 trend 시각화

---

## Phase 5 — OES 구조 확인

### Step 17
대표 spectrum 확인

### Step 18
OES time-wavelength heatmap

### Step 19
Cycle별 OES 변화

### Step 20
Wavelength variance / peak 분석

---

## Phase 6 — Day / Lot 변화

### Step 21
Day별 Etch Depth 비교

### Step 22
Day별 wafer 1 → 10 trajectory

### Step 23
Day별 cycle trend 비교

### Step 24
Day × Wafer Order × Etch Depth 관계 확인

---

## Phase 7 — 모델링 Dataset 설계

EDA 결과를 바탕으로 최종적으로 다음 table을 만든다.

| day | lot | wafer_order | cycle_feature_1 | cycle_feature_2 | process_feature | oes_feature | conditioning | etch_depth |
|---|---|---:|---:|---:|---:|---:|---|---:|

여기서 cycle feature는 단순 평균이 아니라

```text
Cycle 1 → 100의 형태
```

를 최대한 보존하도록 설계한다.

예:

```text
early_mean
middle_mean
late_mean
cycle_slope
cycle_variance
late_minus_early
```

---

# 8. 데이터 분할 원칙

이 프로젝트에서는 Random Split을 기본값으로 사용하지 않는다.

이유:

같은 Day / Lot에 속한 wafer는

- 동일한 conditioning
- 유사한 chamber history
- 연속적인 process state

를 공유한다.

따라서 같은 lot의 wafer 일부가 train,
다른 wafer가 test에 들어가면 leakage에 가까운 상황이 발생할 수 있다.

후보 검증 방식

```text
GroupKFold by Lot
Leave-One-Lot-Out
Leave-One-Day-Out
```

Day 간 generalization을 보고 싶다면

```text
Leave-One-Day-Out
```

이 가장 강한 검증 방식 중 하나가 된다.

단, 실제 Day와 Lot의 관계를 확인한 뒤 최종 split 전략을 결정한다.

---


# 9. EDA 이후 Feature Selection 전략

## 9.1 Target과 Feature 구분

본 프로젝트에서 `Etch Depth`는 **예측 대상(Target, y)** 이다.

```text
X = Process / OES / Cycle-derived features / Wafer context
y = Etch Depth
```

따라서 Etch Depth 자체를 feature로 사용하는 것이 아니라,
Etch Depth와 관계가 있는 입력 변수들을 탐색하고 선택한다.

---

## 9.2 현재 EDA에서 확인된 Lot / Wafer Order 해석

현재 EDA에서는 **모든 Lot에서 Wafer 1 → 10으로 진행될수록 Etch Depth가 감소하는 공통 경향**이 관찰되었다.

따라서 `wafer_order`는 단순 후보 변수를 넘어,
Lot 내부에서 누적되는 chamber/process drift를 간접적으로 나타낼 가능성이 있는 **중요한 context feature 후보**로 본다.

다만 `wafer_order` 자체가 원인이라고 단정하지 않는다.
실제 원인은 pressure, power, gas flow, OES 등 공정 상태의 누적 변화일 수 있으므로,
Wafer 1 → 10 방향으로 어떤 Process/OES feature가 함께 변하는지 추가 EDA를 수행한다.

분석 방향:

1. Lot별 `wafer_order → Etch Depth` trajectory 확인
2. Lot별 `wafer_order → Process/OES feature` trajectory 확인
3. Etch Depth 감소와 함께 반복적으로 변화하는 공정 변수를 탐색
4. `wafer_order` 포함/제외 모델을 Group-based validation으로 비교
5. 가능하다면 `wafer_order` 자체보다 실제 drift를 표현하는 Process/OES feature로 설명

즉,

```text
Wafer Order 증가
        ↓
Process / Plasma State 변화?
        ↓
Etch Depth 감소
```

의 연결 구조를 검증한다.

---

## 9.3 Conditioning 변수 해석

Conditioning 반복 횟수 **1 / 3 / 9**에 따른 Etch Depth 변화는 현재 EDA에서 명확한 단조 추세가 관찰되지 않았다.
README에서도 conditioning influence에 대해 명확한 trend를 확립하지 못했다고 설명한다.

따라서 `conditioning_count`를 단순 연속형 숫자(1 < 3 < 9)로 해석하지 않고,
우선 **categorical context variable**로 취급한다.

예:

```text
conditioning_count = {1, 3, 9}
conditioning_material = {Chuck, Si, SiO2}
```

이 변수들은 feature 후보로 유지하되,
최종적으로는 Group-based validation에서 실제 일반화 성능 기여 여부를 확인한다.

성능 개선이 없거나 Lot 간 일관성이 없다면 최종 모델에서 제외할 수 있다.

---

## 9.4 Feature Candidate 생성

Wafer 하나의 최종 Etch Depth를 예측하기 위해
각 wafer의 Cycle 1 → 100 Process/OES 시계열에서 후보 feature를 생성한다.

### Process Feature 후보

```text
mean
std
min
max
median
range
slope
early_mean
late_mean
late_minus_early
cycle_to_cycle_variation
```

단, early / late 구간은 실제 시각화 결과를 확인한 후 정의한다.

### OES Feature 후보

```text
selected wavelength peak intensity
wavelength-wise mean / variance
cycle-wise OES trend
spectral band aggregation
PCA components
domain-informed wavelength features
```

---

## 9.5 Feature Selection 방법

Feature selection은 하나의 방법으로 결정하지 않는다.

### 1) EDA / Domain Screening
물리적으로 의미가 없거나 데이터 품질이 나쁜 변수,
거의 변하지 않는 변수 등을 제거한다.

### 2) Correlation Analysis

```text
Pearson
Spearman
```

상관계수는 1차 screening에 사용한다.
상관계수만으로 최종 feature를 결정하지 않는다.

이유:
- 비선형 관계를 놓칠 수 있음
- 변수 간 interaction을 반영하지 못함
- 다중공선성이 존재할 수 있음

### 3) Redundancy / Multicollinearity 확인
feature끼리 지나치게 높은 상관을 보이면 중복 정보를 줄이는 것을 검토한다.

### 4) Baseline Model

```text
wafer-level process mean / std
        ↓
Etch Depth
```

### 5) SHAP / Model-based Importance

Random Forest / XGBoost 기반 모델에서 어떤 feature가 prediction에 실제로 사용되는지 확인한다.

SHAP를 통해:
- Global importance
- Feature direction
- Nonlinear effect
- Interaction 후보

를 탐색한다.

단, SHAP importance가 높다고 해서 그 변수가 원인(cause)이라는 뜻은 아니다.

### 6) Ablation Test

```text
Baseline
vs
Baseline + Cycle Features
vs
Baseline + OES Features
vs
Baseline + Cycle + OES
vs
Baseline + Wafer Order / Context
```

를 같은 validation 조건에서 비교한다.

---

## 9.6 최종 Feature 선택 기준

```text
1. 공정적으로 설명 가능
2. Etch Depth와 통계적 / 모델적 관계가 존재
3. 새로운 Lot에 대한 validation 성능을 실제로 개선
```

최종 흐름:

```text
EDA
→ Domain reasoning
→ Correlation / Redundancy
→ Baseline
→ SHAP
→ Ablation
→ Group-based Validation
```
