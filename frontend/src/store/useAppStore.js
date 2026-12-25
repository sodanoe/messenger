import { create } from 'zustand';
import { authSlice } from './authSlice';
import { chatSlice } from './chatSlice';
import { composerSlice } from './composerSlice';
import { messageSlice } from './messageSlice';

export { sameSession } from './authSlice';

const useAppStore = create((set, get) => ({
  ...authSlice(set, get),
  ...chatSlice(set, get),
  ...composerSlice(set, get),
  ...messageSlice(set),
}));

export default useAppStore;
