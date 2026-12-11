<script setup>
import { computed, ref } from 'vue'
import { createFarm, deleteFarm, updateFarm } from '@/api/myfarm'
import { fieldErrors } from '@/api/interceptors'
import BaseButton from '@/components/common/BaseButton.vue'
import BaseInput from '@/components/common/BaseInput.vue'
import ItemSelect from '@/components/common/ItemSelect.vue'
import { STAGES, farmBody } from '@/utils/myfarm'

// SCR-019 내 농사 추가·수정 폼 (REQ-AGT-001, docs/api.md 2.11).
// farm이 없으면 추가(POST), 있으면 수정(PATCH)·삭제(DELETE). 품목은 추가할 때만 고른다.
// 입력 규칙 검사는 서버가 하고, 결과는 부모에 알린다.
const props = defineProps({
  farm: { type: Object, default: null }, // 수정할 내 농사
  items: { type: Array, required: true }, // GET /api/items
  takenItemIds: { type: Array, default: () => [] }, // 이미 등록한 품목 (추가할 때 목록에서 뺀다)
  defaultItemId: { type: Number, default: null },
})
const emit = defineEmits(['saved', 'deleted', 'cancel'])

const isEdit = computed(() => props.farm !== null)
const choices = computed(() => props.items.filter((it) => !props.takenItemIds.includes(it.item_id)))

const form = ref({
  item_id:
    props.farm?.item_id ??
    (choices.value.some((it) => it.item_id === props.defaultItemId) ? props.defaultItemId : null),
  stage: props.farm?.stage ?? 'GROWING',
  expected_volume_kg: props.farm?.expected_volume_kg ?? '',
})
const errors = ref({})
const formError = ref('')
const saving = ref(false)
const deleting = ref(false)

const first = (field) => errors.value[field]?.[0] ?? ''

function showError(e, fallback) {
  errors.value = fieldErrors(e)
  // 칸별 오류가 아니면(409 이미 등록, 404 등) 폼 위에 문장으로. 5xx는 인터셉터가 토스트를 띄운다
  if (!Object.keys(errors.value).length) {
    formError.value = e.apiError?.status < 500 && e.apiError?.message ? e.apiError.message : fallback
  }
}

async function save() {
  errors.value = {}
  formError.value = ''
  if (!isEdit.value && !form.value.item_id) {
    errors.value = { item_id: ['품목을 골라 주세요.'] }
    return
  }
  saving.value = true
  try {
    const body = farmBody(form.value, isEdit.value)
    emit('saved', isEdit.value ? await updateFarm(props.farm.id, body) : await createFarm(body))
  } catch (e) {
    showError(e, '저장하지 못했습니다.')
  } finally {
    saving.value = false
  }
}

async function remove() {
  if (!window.confirm(`내 농사에서 ${props.farm.item_name}을(를) 삭제할까요?`)) return
  deleting.value = true
  formError.value = ''
  try {
    await deleteFarm(props.farm.id)
    emit('deleted', props.farm.id)
  } catch (e) {
    showError(e, '삭제하지 못했습니다.')
  } finally {
    deleting.value = false
  }
}
</script>

<template>
  <form class="farm-form" novalidate @submit.prevent="save">
    <h2 class="card-title">{{ isEdit ? `${farm.item_name} 수정` : '내 농사 추가' }}</h2>
    <p v-if="formError" class="error" role="alert">{{ formError }}</p>

    <div v-if="!isEdit" class="field">
      <label for="farm-item">키우는 품목</label>
      <ItemSelect id="farm-item" v-model="form.item_id" :items="choices" :invalid="!!first('item_id')" />
      <p v-if="first('item_id')" class="msg error">{{ first('item_id') }}</p>
    </div>

    <fieldset class="field">
      <legend>지금 단계</legend>
      <div class="stages">
        <label v-for="s in STAGES" :key="s.value" class="stage" :class="{ active: form.stage === s.value }">
          <input v-model="form.stage" type="radio" name="farm-stage" :value="s.value" />
          <strong>{{ s.label }}</strong>
          <span>{{ s.description }}</span>
        </label>
      </div>
      <p v-if="first('stage')" class="msg error">{{ first('stage') }}</p>
    </fieldset>

    <BaseInput
      v-model="form.expected_volume_kg"
      label="예상 수확량 또는 팔 물량 (kg)"
      type="number"
      min="0.1"
      step="0.1"
      inputmode="decimal"
      :error="first('expected_volume_kg')"
      hint="몰라도 됩니다. 비워 두면 나중에 넣을 수 있어요"
    />

    <div class="actions">
      <BaseButton v-if="isEdit" variant="danger" :loading="deleting" :disabled="saving" @click="remove">삭제</BaseButton>
      <span class="spacer" />
      <BaseButton :disabled="saving || deleting" @click="emit('cancel')">취소</BaseButton>
      <BaseButton variant="primary" type="submit" :loading="saving" :disabled="deleting">저장</BaseButton>
    </div>
  </form>
</template>

<style scoped>
.farm-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}
.field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  border: 0;
  padding: 0;
  margin: 0;
  min-width: 0;
}
label[for],
legend {
  font-size: var(--font-size-sm);
  font-weight: 700;
  color: var(--color-heading);
  padding: 0;
}
legend {
  margin-bottom: var(--space-1);
}
.stages {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: var(--space-2);
}
.stage {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--space-3);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius);
  cursor: pointer;
}
.stage span {
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.stage.active {
  border-color: var(--color-heading);
  background: var(--color-background-mute);
}
.stage:has(input:focus-visible) {
  box-shadow: var(--focus-ring);
}
.stage input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.msg {
  font-size: var(--font-size-sm);
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.spacer {
  flex: 1;
}
</style>
