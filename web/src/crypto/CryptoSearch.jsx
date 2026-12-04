import { useCallback } from 'react'
import WebApp from '@twa-dev/sdk'
import { api } from '../api/client'
import CryptoPicker from './CryptoPicker'

export default function CryptoSearch({ target }) {
  const [, chat, token, mode] = target
  const path = '/api/crypto/' + chat + '/' + token
  const load = useCallback(() => api.get(path), [path])
  const apply = (field, value) => api.post(path, { field, value })
  function close() {
    if (WebApp.initData) WebApp.close()
    else location.assign('/')
  }
  return <CryptoPicker initialMode={mode} load={load} apply={apply} close={close}/>
}
