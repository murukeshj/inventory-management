<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card budget-card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budget') }}</h3>
          <span class="budget-readout">{{ currencySymbol }}{{ formatMoney(budget) }}</span>
        </div>
        <div class="slider-row">
          <span class="slider-bound">{{ currencySymbol }}0</span>
          <input
            v-model.number="budget"
            type="range"
            class="budget-slider"
            min="0"
            :max="maxBudget"
            :step="STEP"
            :aria-label="t('restocking.budgetLabel')"
          />
          <span class="slider-bound">{{ currencySymbol }}{{ formatMoney(maxBudget) }}</span>
        </div>
      </div>

      <div class="summary-grid">
        <div class="summary-card">
          <div class="summary-label">{{ t('restocking.totalCost') }}</div>
          <div class="summary-value">{{ currencySymbol }}{{ formatMoney(totalCost) }}</div>
        </div>
        <div class="summary-card">
          <div class="summary-label">{{ t('restocking.remaining') }}</div>
          <div class="summary-value">{{ currencySymbol }}{{ formatMoney(remainingBudget) }}</div>
        </div>
        <div class="summary-card">
          <div class="summary-label">{{ t('restocking.leadTime') }}</div>
          <div class="summary-value">{{ t('restocking.days', { count: orderLeadTime }) }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">
            {{ t('restocking.recommendedItems') }}
            <span v-if="recommendation.length" class="selected-count">
              ({{ t('restocking.selectedCount', { selected: selectedItems.length, total: recommendation.length }) }})
            </span>
          </h3>
          <button
            type="button"
            class="place-order-btn"
            :disabled="selectedItems.length === 0 || submitting"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="orderError" class="order-message order-error" role="alert">{{ orderError }}</div>
        <div v-if="placedOrder" class="order-message order-success" role="status">
          <strong>{{ t('restocking.successTitle') }}</strong>
          <span>{{ t('restocking.successOrderId') }}: {{ placedOrder.id }}</span>
          <span>{{ t('restocking.successTotal') }}: {{ currencySymbol }}{{ formatMoney(placedOrder.total_cost) }}</span>
          <span>{{ t('restocking.successLeadTime') }}: {{ t('restocking.days', { count: placedOrder.lead_time_days }) }}</span>
          <span>{{ t('restocking.expectedDelivery') }}: {{ formatDate(placedOrder.expected_delivery_date) }}</span>
          <router-link to="/orders" class="order-link">{{ t('restocking.viewOrders') }}</router-link>
        </div>

        <div v-if="recommendation.length === 0" class="empty-state">
          {{ t('restocking.emptyState') }}
        </div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th class="col-check">{{ t('restocking.table.select') }}</th>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.name') }}</th>
                <th>{{ t('restocking.table.supplier') }}</th>
                <th>{{ t('restocking.table.quantity') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.lineCost') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in recommendation" :key="item.item_sku">
                <td class="col-check">
                  <input
                    type="checkbox"
                    :checked="ticked.has(item.item_sku)"
                    :aria-label="t('restocking.selectItem', { sku: item.item_sku })"
                    @change="toggleItem(item.item_sku)"
                  />
                </td>
                <td><strong>{{ item.item_sku }}</strong></td>
                <td>{{ translateProductName(item.item_name) }}</td>
                <td>{{ item.supplier }}</td>
                <td>{{ item.quantity }}</td>
                <td>{{ currencySymbol }}{{ formatMoney(item.unit_cost) }}</td>
                <td><strong>{{ currencySymbol }}{{ formatMoney(item.lineCost) }}</strong></td>
                <td>{{ item.lead_time_days }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'

const STEP = 100

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, currentLocale, translateProductName } = useI18n()

    const currencySymbol = computed(() => {
      return currentCurrency.value === 'JPY' ? '¥' : '$'
    })

    const loading = ref(true)
    const error = ref(null)
    const forecasts = ref([])
    const budget = ref(0)
    const ticked = ref(new Set())
    const submitting = ref(false)
    const orderError = ref(null)
    const placedOrder = ref(null)

    // Work in integer cents to avoid floating point overshoot of the budget
    const toCents = (value) => Math.round(value * 100)

    // Candidates: forecasted demand above current demand, largest shortfall first
    const candidates = computed(() => {
      return forecasts.value
        .filter(f => f.forecasted_demand > f.current_demand)
        .map(f => ({ ...f, shortfall: f.forecasted_demand - f.current_demand }))
        .sort((a, b) => {
          if (b.shortfall !== a.shortfall) return b.shortfall - a.shortfall
          return a.item_sku < b.item_sku ? -1 : a.item_sku > b.item_sku ? 1 : 0
        })
    })

    const maxBudget = computed(() => {
      const totalCents = candidates.value.reduce(
        (sum, c) => sum + c.shortfall * toCents(c.unit_cost), 0
      )
      return Math.ceil(totalCents / 100 / STEP) * STEP
    })

    const recommendation = computed(() => {
      let remainingCents = toCents(budget.value)
      const result = []
      for (const c of candidates.value) {
        const unitCents = toCents(c.unit_cost)
        if (unitCents <= 0) continue
        const quantity = Math.min(c.shortfall, Math.floor(remainingCents / unitCents))
        if (quantity <= 0) continue
        const lineCents = quantity * unitCents
        remainingCents -= lineCents
        result.push({ ...c, quantity, lineCost: lineCents / 100 })
        if (remainingCents <= 0) break
      }
      return result
    })

    const selectedItems = computed(() => {
      return recommendation.value.filter(i => ticked.value.has(i.item_sku))
    })

    const totalCost = computed(() => {
      return selectedItems.value.reduce((sum, i) => sum + toCents(i.lineCost), 0) / 100
    })

    const remainingBudget = computed(() => {
      return (toCents(budget.value) - toCents(totalCost.value)) / 100
    })

    const orderLeadTime = computed(() => {
      return selectedItems.value.reduce((max, i) => Math.max(max, i.lead_time_days), 0)
    })

    // Re-recommend and tick everything whenever the recommendation changes
    watch(recommendation, (items) => {
      ticked.value = new Set(items.map(i => i.item_sku))
      orderError.value = null
      placedOrder.value = null
    })

    const toggleItem = (sku) => {
      const next = new Set(ticked.value)
      if (next.has(sku)) next.delete(sku)
      else next.add(sku)
      ticked.value = next
    }

    const loadData = async () => {
      try {
        loading.value = true
        error.value = null
        forecasts.value = await api.getDemandForecasts()
        budget.value = Math.round(maxBudget.value / 2 / STEP) * STEP
        ticked.value = new Set(recommendation.value.map(i => i.item_sku))
      } catch (err) {
        error.value = t('restocking.loadError') + ': ' + err.message
      } finally {
        loading.value = false
      }
    }

    const placeOrder = async () => {
      if (selectedItems.value.length === 0 || submitting.value) return
      try {
        submitting.value = true
        orderError.value = null
        placedOrder.value = null
        placedOrder.value = await api.createRestockOrder({
          budget: budget.value,
          items: selectedItems.value.map(i => ({ item_sku: i.item_sku, quantity: i.quantity }))
        })
      } catch (err) {
        orderError.value = err.response?.data?.detail || t('restocking.errorFallback')
      } finally {
        submitting.value = false
      }
    }

    const formatMoney = (value) => {
      const locale = currentLocale.value === 'ja' ? 'ja-JP' : 'en-US'
      const isWhole = Number.isInteger(value)
      return Number(value).toLocaleString(locale, {
        minimumFractionDigits: isWhole ? 0 : 2,
        maximumFractionDigits: 2
      })
    }

    const formatDate = (dateString) => {
      const date = new Date(dateString)
      if (isNaN(date.getTime())) return dateString
      const locale = currentLocale.value === 'ja' ? 'ja-JP' : 'en-US'
      return date.toLocaleDateString(locale, { year: 'numeric', month: 'short', day: 'numeric' })
    }

    onMounted(loadData)

    return {
      t,
      STEP,
      currencySymbol,
      loading,
      error,
      budget,
      maxBudget,
      ticked,
      recommendation,
      selectedItems,
      totalCost,
      remainingBudget,
      orderLeadTime,
      submitting,
      orderError,
      placedOrder,
      toggleItem,
      placeOrder,
      formatMoney,
      formatDate,
      translateProductName
    }
  }
}
</script>

<style scoped>
.budget-card {
  margin-bottom: 1.5rem;
}

.budget-readout {
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
}

.slider-row {
  display: flex;
  align-items: center;
  gap: 1rem;
}

.slider-bound {
  font-size: 0.813rem;
  color: #64748b;
  min-width: 56px;
}

.slider-bound:last-child {
  text-align: right;
}

.budget-slider {
  flex: 1;
  -webkit-appearance: none;
  appearance: none;
  height: 6px;
  border-radius: 3px;
  background: #e2e8f0;
  outline: none;
  cursor: pointer;
}

.budget-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: #0f172a;
  border: 2px solid white;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.4);
}

.budget-slider::-moz-range-thumb {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #0f172a;
  border: 2px solid white;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.4);
}

.budget-slider::-moz-range-track {
  height: 6px;
  border-radius: 3px;
  background: #e2e8f0;
}

.budget-slider:focus-visible {
  box-shadow: 0 0 0 3px rgba(100, 116, 139, 0.35);
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 1.5rem;
  margin-bottom: 1.5rem;
}

.summary-card {
  background: white;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 1.25rem 1.5rem;
}

.summary-label {
  font-size: 0.813rem;
  font-weight: 600;
  color: #64748b;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}

.summary-value {
  margin-top: 0.5rem;
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
}

.selected-count {
  font-size: 0.875rem;
  font-weight: 500;
  color: #64748b;
}

.col-check {
  width: 70px;
  text-align: center;
}

.place-order-btn {
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 6px;
  padding: 0.5rem 1.25rem;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.2s;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  color: #64748b;
  cursor: not-allowed;
}

.order-message {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 1.5rem;
  margin: 0 0 1rem;
  padding: 0.75rem 1rem;
  border-radius: 8px;
  font-size: 0.875rem;
}

.order-success {
  background: #d1fae5;
  border: 1px solid #a7f3d0;
  color: #065f46;
}

.order-error {
  background: #fee2e2;
  border: 1px solid #fecaca;
  color: #991b1b;
}

.order-link {
  color: #2563eb;
  font-weight: 600;
  text-decoration: none;
}

.order-link:hover {
  text-decoration: underline;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: #64748b;
}
</style>
