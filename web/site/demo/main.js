import { mount } from 'svelte';
import '../../src/app.css';
import './demo.css';
import App from '../../src/App.svelte';
import { start } from './backend.js';

start();
mount(App, { target: document.getElementById('app') });
