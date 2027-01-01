import { useState } from 'react'
import * as Select from '@radix-ui/react-select'
import { Check, ChevronDown } from 'lucide-react'
import './dropdown.css'

export default function Dropdown({
  value, onChange, options, placeholder = 'Выберите', ariaLabel, className = '', compact = false,
  triggerClass, disabled, id, name, defaultValue,
}) {
  const [local, setLocal] = useState(defaultValue)
  const selected = onChange ? value : local
  const current = options.find(item => String(item.value) === String(selected))
  // Radix reserves the empty string for clearing the selection.
  const keyOf = item => 'v:' + item.value
  function choose(key) {
    const item = options.find(option => keyOf(option) === key)
    if (!item) return
    if (onChange) onChange(item.value)
    else setLocal(item.value)
  }

  const field = <Select.Root value={current ? keyOf(current) : ''} onValueChange={choose}
    disabled={disabled || !options.length}>
    <Select.Trigger id={id} aria-label={ariaLabel}
      className={'app-select ' + (triggerClass ?? ('app-select-default' + (compact ? ' is-compact' : '')))}>
      <span className="app-select-label"><Select.Value placeholder={placeholder} /></span>
      <Select.Icon asChild><ChevronDown size={16} aria-hidden /></Select.Icon>
    </Select.Trigger>
    <Select.Portal>
      <Select.Content className="app-options" position="popper" sideOffset={6} collisionPadding={12}>
        <Select.Viewport className="app-options-list">
          {options.map(item => <Select.Item className="app-option" key={keyOf(item)} value={keyOf(item)} disabled={item.disabled}>
            <Select.ItemText>{item.label}</Select.ItemText>
            <Select.ItemIndicator><Check size={18} strokeWidth={2.5} /></Select.ItemIndicator>
          </Select.Item>)}
        </Select.Viewport>
      </Select.Content>
    </Select.Portal>
    {name && <input type="hidden" name={name} value={current?.value ?? ''} disabled={disabled} />}
  </Select.Root>

  return triggerClass == null ? <div className={'min-w-0 ' + className}>{field}</div> : field
}
