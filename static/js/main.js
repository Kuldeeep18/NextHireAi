// SkillMatrix Platform - Main JavaScript

// Attach the CSRF token to every same-origin state-changing fetch request.
(function installCsrfFetchProtection() {
    const nativeFetch = window.fetch.bind(window);
    const unsafeMethods = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

    window.fetch = function (input, init = {}) {
        const request = input instanceof Request ? input : null;
        const method = (init.method || request?.method || 'GET').toUpperCase();
        const requestUrl = new URL(request ? request.url : input, window.location.href);

        if (unsafeMethods.has(method) && requestUrl.origin === window.location.origin) {
            const tokenElement = document.querySelector('meta[name="csrf-token"]');
            const token = tokenElement?.content;

            if (token) {
                const headers = new Headers(request?.headers);
                new Headers(init.headers).forEach((value, name) => headers.set(name, value));
                headers.set('X-CSRFToken', token);
                init = { ...init, headers };
            }
        }

        return nativeFetch(input, init);
    };
})();

// Global variables
let currentUser = null;
let dashboardCharts = {};

// Initialize application
document.addEventListener('DOMContentLoaded', function() {
    initializeApp();
    initializeNavigation();
});

function initializeNavigation() {
    // Add page transition class to main content
    const mainContent = document.querySelector('main');
    if (mainContent) {
        mainContent.classList.add('page-transition');
    }
    
    // Handle navigation active states
    updateActiveNavigation();
}

function updateActiveNavigation() {
    const currentPath = window.location.pathname;
    const navLinks = document.querySelectorAll('.nav-item-custom, .upload-cta');
    
    navLinks.forEach(link => {
        const href = link.getAttribute('href');
        if (href && currentPath.startsWith(href) && href !== '/') {
            link.classList.add('active');
        } else if (href === '/' && currentPath === '/') {
            link.classList.add('active');
        }
    });
}

function initializeApp() {
    // Check authentication status
    checkAuthStatus();
    
    // Initialize tooltips
    initializeTooltips();
    
    // Initialize common event listeners
    initializeEventListeners();
    
    // Initialize page-specific functionality
    const currentPage = getCurrentPage();
    initializePageSpecific(currentPage);
}

function getCurrentPage() {
    const path = window.location.pathname;
    if (path.includes('/dashboard')) return 'dashboard';
    if (path.includes('/cv/upload')) return 'upload';
    if (path.includes('/auth/login')) return 'login';
    if (path.includes('/auth/register')) return 'register';
    return 'landing';
}

async function checkAuthStatus() {
    try {
        const response = await fetch('/auth/check-session');
        const result = await response.json();
        
        if (result.authenticated) {
            currentUser = {
                id: result.user_id,
                username: result.username,
                email: result.email
            };
        }
    } catch (error) {
        console.log('Not authenticated or session check failed');
    }
}

function initializeTooltips() {
    // Initialize Bootstrap tooltips
    const tooltipTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="tooltip"]'));
    tooltipTriggerList.map(function (tooltipTriggerEl) {
        return new bootstrap.Tooltip(tooltipTriggerEl);
    });
}

function initializeEventListeners() {
    // Global error handler for fetch requests
    window.addEventListener('unhandledrejection', function(event) {
        console.error('Unhandled promise rejection:', event.reason);
        showNotification('An unexpected error occurred. Please try again.', 'error');
    });
    
    // Handle navigation clicks
    document.addEventListener('click', function(e) {
        if (e.target.matches('[data-action]')) {
            handleActionClick(e);
        }
    });
}

function handleActionClick(event) {
    event.preventDefault();
    const action = event.target.getAttribute('data-action');
    const target = event.target.getAttribute('data-target');
    
    switch (action) {
        case 'analyze-job':
            startJobAnalysis(target);
            break;
        case 'compare-roles':
            startRoleComparison();
            break;
        case 'upload-cv':
            window.location.href = '/cv/upload';
            break;
        default:
            console.log('Unknown action:', action);
    }
}

function initializePageSpecific(page) {
    switch (page) {
        case 'dashboard':
            initializeDashboard();
            break;
        case 'upload':
            initializeUpload();
            break;
        case 'login':
        case 'register':
            initializeAuth();
            break;
    }
}

// Dashboard functionality
function initializeDashboard() {
    loadDashboardData();
    setupDashboardEventListeners();
}

function setupDashboardEventListeners() {
    // Refresh dashboard data
    const refreshBtn = document.getElementById('refreshDashboard');
    if (refreshBtn) {
        refreshBtn.addEventListener('click', loadDashboardData);
    }
    
    // Quick action buttons
    const quickActions = document.querySelectorAll('.quick-action');
    quickActions.forEach(button => {
        button.addEventListener('click', function() {
            const action = this.getAttribute('data-action');
            handleQuickAction(action);
        });
    });
}

function handleQuickAction(action) {
    switch (action) {
        case 'new-analysis':
            startJobAnalysis();
            break;
        case 'upload-cv':
            window.location.href = '/cv/upload';
            break;
        case 'view-history':
            viewAnalysisHistory();
            break;
        case 'skill-insights':
            viewSkillInsights();
            break;
    }
}

// Upload functionality
function initializeUpload() {
    setupFileUpload();
}

function setupFileUpload() {
    const uploadArea = document.getElementById('uploadArea');
    const fileInput = document.getElementById('cv_file');
    
    if (!uploadArea || !fileInput) return;
    
    // Drag and drop events
    uploadArea.addEventListener('dragover', handleDragOver);
    uploadArea.addEventListener('dragleave', handleDragLeave);
    uploadArea.addEventListener('drop', handleDrop);
    
    // File input change
    fileInput.addEventListener('change', handleFileSelect);
}

function handleDragOver(e) {
    e.preventDefault();
    e.currentTarget.classList.add('dragover');
}

function handleDragLeave(e) {
    e.preventDefault();
    e.currentTarget.classList.remove('dragover');
}

function handleDrop(e) {
    e.preventDefault();
    e.currentTarget.classList.remove('dragover');
    
    const files = e.dataTransfer.files;
    if (files.length > 0) {
        const fileInput = document.getElementById('cv_file');
        fileInput.files = files;
        handleFileSelect({ target: fileInput });
    }
}

function handleFileSelect(e) {
    const file = e.target.files[0];
    if (file) {
        validateAndDisplayFile(file);
    }
}

function validateAndDisplayFile(file) {
    // Validate file type
    const allowedTypes = ['application/pdf', 'application/msword', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'];
    if (!allowedTypes.includes(file.type)) {
        showNotification('Please select a PDF, DOC, or DOCX file.', 'error');
        return false;
    }
    
    // Validate file size (16MB)
    if (file.size > 16 * 1024 * 1024) {
        showNotification('File size must be less than 16MB.', 'error');
        return false;
    }
    
    // Display file info
    displayFileInfo(file);
    return true;
}

function displayFileInfo(file) {
    const fileInfo = document.getElementById('fileInfo');
    const fileName = document.getElementById('fileName');
    const fileSize = document.getElementById('fileSize');
    const uploadBtn = document.getElementById('uploadBtn');
    
    if (fileName) fileName.textContent = file.name;
    if (fileSize) fileSize.textContent = formatFileSize(file.size);
    if (fileInfo) fileInfo.classList.remove('d-none');
    if (uploadBtn) uploadBtn.disabled = false;
}

function formatFileSize(bytes) {
    if (bytes === 0) return '0 Bytes';
    const k = 1024;
    const sizes = ['Bytes', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
}

// Authentication functionality
function initializeAuth() {
    setupPasswordToggle();
    setupFormValidation();
}

function setupPasswordToggle() {
    // Select all password toggle buttons by class
    const toggleButtons = document.querySelectorAll('.password-toggle-btn');
    
    toggleButtons.forEach(button => {
        button.addEventListener('click', function(e) {
            e.preventDefault();
            e.stopPropagation();
            
            // Find the closest input field within the same wrapper
            const wrapper = this.closest('.password-input-wrapper');
            if (!wrapper) return;
            
            const passwordInput = wrapper.querySelector('.password-input');
            if (!passwordInput) return;
            
            togglePasswordVisibility(passwordInput, this);
        });
    });
}

function togglePasswordVisibility(input, button) {
    const isPassword = input.getAttribute('type') === 'password';
    const newType = isPassword ? 'text' : 'password';
    input.setAttribute('type', newType);
    
    // Update icon
    const icon = button.querySelector('i');
    if (icon) {
        if (isPassword) {
            icon.classList.remove('fa-eye');
            icon.classList.add('fa-eye-slash');
            button.setAttribute('aria-label', 'Hide password');
        } else {
            icon.classList.remove('fa-eye-slash');
            icon.classList.add('fa-eye');
            button.setAttribute('aria-label', 'Show password');
        }
    }
    
    // Keep focus on input
    input.focus();
}

function setupFormValidation() {
    const forms = document.querySelectorAll('form[data-validate]');
    forms.forEach(form => {
        form.addEventListener('submit', function(e) {
            if (!validateForm(this)) {
                e.preventDefault();
            }
        });
    });
}

function validateForm(form) {
    const inputs = form.querySelectorAll('input[required]');
    let isValid = true;
    
    inputs.forEach(input => {
        if (!input.value.trim()) {
            showFieldError(input, 'This field is required');
            isValid = false;
        } else {
            clearFieldError(input);
        }
    });
    
    return isValid;
}

function showFieldError(input, message) {
    input.classList.add('is-invalid');
    
    let feedback = input.parentNode.querySelector('.invalid-feedback');
    if (!feedback) {
        feedback = document.createElement('div');
        feedback.className = 'invalid-feedback';
        input.parentNode.appendChild(feedback);
    }
    feedback.textContent = message;
}

function clearFieldError(input) {
    input.classList.remove('is-invalid');
    const feedback = input.parentNode.querySelector('.invalid-feedback');
    if (feedback) {
        feedback.remove();
    }
}

// Notification system
function showNotification(message, type = 'info', duration = 5000) {
    const notification = createNotificationElement(message, type);
    document.body.appendChild(notification);
    
    // Trigger animation
    setTimeout(() => notification.classList.add('show'), 100);
    
    // Auto-dismiss
    setTimeout(() => {
        notification.classList.remove('show');
        setTimeout(() => {
            if (notification.parentNode) {
                notification.parentNode.removeChild(notification);
            }
        }, 300);
    }, duration);
}

function createNotificationElement(message, type) {
    const notification = document.createElement('div');
    notification.className = `alert alert-${getBootstrapAlertType(type)} alert-dismissible fade position-fixed`;
    notification.style.cssText = 'top: 20px; right: 20px; z-index: 9999; min-width: 300px; max-width: 500px;';
    
    const icon = getNotificationIcon(type);
    notification.innerHTML = `
        <i class="${icon} me-2"></i>
        ${message}
        <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
    `;
    
    return notification;
}

function getBootstrapAlertType(type) {
    const typeMap = {
        'success': 'success',
        'error': 'danger',
        'warning': 'warning',
        'info': 'info'
    };
    return typeMap[type] || 'info';
}

function getNotificationIcon(type) {
    const iconMap = {
        'success': 'fas fa-check-circle',
        'error': 'fas fa-exclamation-circle',
        'warning': 'fas fa-exclamation-triangle',
        'info': 'fas fa-info-circle'
    };
    return iconMap[type] || 'fas fa-info-circle';
}

// API helper functions
async function apiRequest(url, options = {}) {
    const defaultOptions = {
        headers: {
            'Content-Type': 'application/json',
        },
    };
    
    const mergedOptions = { ...defaultOptions, ...options };
    
    try {
        const response = await fetch(url, mergedOptions);
        const data = await response.json();
        
        if (!response.ok) {
            throw new Error(data.error || `HTTP error! status: ${response.status}`);
        }
        
        return data;
    } catch (error) {
        console.error('API request failed:', error);
        throw error;
    }
}

// Loading state management
function showLoading(element, message = 'Loading...') {
    if (typeof element === 'string') {
        element = document.getElementById(element);
    }
    
    if (!element) return;
    
    const loadingOverlay = document.createElement('div');
    loadingOverlay.className = 'loading-overlay';
    loadingOverlay.innerHTML = `
        <div class="text-center">
            <div class="spinner-border text-primary mb-2" role="status">
                <span class="visually-hidden">Loading...</span>
            </div>
            <div>${message}</div>
        </div>
    `;
    
    element.style.position = 'relative';
    element.appendChild(loadingOverlay);
    
    return loadingOverlay;
}

function hideLoading(element) {
    if (typeof element === 'string') {
        element = document.getElementById(element);
    }
    
    if (!element) return;
    
    const loadingOverlay = element.querySelector('.loading-overlay');
    if (loadingOverlay) {
        loadingOverlay.remove();
    }
}

// Chart utilities
function createChart(canvasId, config) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return null;
    
    const ctx = canvas.getContext('2d');
    return new Chart(ctx, config);
}

function destroyChart(chartInstance) {
    if (chartInstance && typeof chartInstance.destroy === 'function') {
        chartInstance.destroy();
    }
}

// Utility functions
function debounce(func, wait) {
    let timeout;
    return function executedFunction(...args) {
        const later = () => {
            clearTimeout(timeout);
            func(...args);
        };
        clearTimeout(timeout);
        timeout = setTimeout(later, wait);
    };
}

function throttle(func, limit) {
    let inThrottle;
    return function() {
        const args = arguments;
        const context = this;
        if (!inThrottle) {
            func.apply(context, args);
            inThrottle = true;
            setTimeout(() => inThrottle = false, limit);
        }
    };
}

function formatDate(dateString) {
    const date = new Date(dateString);
    return date.toLocaleDateString('en-US', {
        year: 'numeric',
        month: 'short',
        day: 'numeric'
    });
}

function formatPercentage(value, decimals = 1) {
    return `${parseFloat(value).toFixed(decimals)}%`;
}

// Export functions for global use
window.CVIntelligence = {
    showNotification,
    apiRequest,
    showLoading,
    hideLoading,
    createChart,
    destroyChart,
    formatDate,
    formatPercentage,
    debounce,
    throttle
};


// Theme Toggle Functionality
function initializeThemeToggle() {
    const themeToggle = document.getElementById('themeToggle');
    if (!themeToggle) return;
    
    // Load saved theme preference or default to light
    const savedTheme = localStorage.getItem('theme') || 'light';
    setTheme(savedTheme, false); // Don't animate on initial load
    
    // Toggle theme on button click
    themeToggle.addEventListener('click', function() {
        const currentTheme = document.documentElement.getAttribute('data-theme');
        const newTheme = currentTheme === 'dark' ? 'light' : 'dark';
        setTheme(newTheme, true);
        
        // Add rotation animation effect
        this.style.transform = 'rotate(360deg)';
        setTimeout(() => {
            this.style.transform = '';
        }, 500);
    });
    
    // Keyboard shortcut: Ctrl/Cmd + Shift + D
    document.addEventListener('keydown', function(e) {
        if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key === 'D') {
            e.preventDefault();
            themeToggle.click();
        }
    });
}

function setTheme(theme, animate = true) {
    if (animate) {
        // Add theme switching animation
        document.body.classList.add('theme-switching');
        
        // Set theme after a brief delay for smooth transition
        setTimeout(() => {
            document.documentElement.setAttribute('data-theme', theme);
            localStorage.setItem('theme', theme);
            
            // Update meta theme-color for mobile browsers
            updateMetaThemeColor(theme);
            
            // Update tooltip text
            updateThemeToggleTooltip(theme);
            
            // Remove animation class
            setTimeout(() => {
                document.body.classList.remove('theme-switching');
            }, 500);
        }, 50);
    } else {
        // Set theme immediately without animation
        document.documentElement.setAttribute('data-theme', theme);
        localStorage.setItem('theme', theme);
        updateMetaThemeColor(theme);
        updateThemeToggleTooltip(theme);
    }
}

function updateThemeToggleTooltip(theme) {
    const themeToggle = document.getElementById('themeToggle');
    if (!themeToggle) return;
    
    const tooltipText = theme === 'dark' 
        ? 'Switch to Light Mode (Ctrl+Shift+D)' 
        : 'Switch to Dark Mode (Ctrl+Shift+D)';
    
    themeToggle.setAttribute('title', tooltipText);
    themeToggle.setAttribute('data-bs-original-title', tooltipText);
    
    // Update Bootstrap tooltip if it exists
    const tooltip = bootstrap.Tooltip.getInstance(themeToggle);
    if (tooltip) {
        tooltip.dispose();
        new bootstrap.Tooltip(themeToggle);
    }
}

function updateMetaThemeColor(theme) {
    let metaThemeColor = document.querySelector('meta[name="theme-color"]');
    if (!metaThemeColor) {
        metaThemeColor = document.createElement('meta');
        metaThemeColor.name = 'theme-color';
        document.head.appendChild(metaThemeColor);
    }
    
    // Set appropriate color based on theme
    metaThemeColor.content = theme === 'dark' ? '#1a1d2e' : '#ffffff';
}

// Initialize theme toggle when DOM is ready
document.addEventListener('DOMContentLoaded', function() {
    initializeThemeToggle();
});


// Chart.js Dark Mode Support
function getChartColors(theme) {
    const isDark = theme === 'dark';
    
    return {
        // Text colors - Use white for dark mode
        textColor: isDark ? '#ffffff' : '#1a202c',
        textSecondary: isDark ? '#f9fafb' : '#4a5568',
        textTertiary: isDark ? '#e5e7eb' : '#718096',
        
        // Grid colors
        gridColor: isDark ? 'rgba(255, 255, 255, 0.15)' : 'rgba(0, 0, 0, 0.1)',
        
        // Background colors
        backgroundColor: isDark ? '#1a1d2e' : '#ffffff',
        
        // Chart colors (vibrant for both themes)
        primary: isDark ? '#8b9aee' : '#667eea',
        success: isDark ? '#34d399' : '#10b981',
        warning: isDark ? '#fbbf24' : '#f59e0b',
        danger: isDark ? '#f87171' : '#ef4444',
        info: isDark ? '#8b9aee' : '#3b82f6',
        
        // Gradient colors for charts
        primaryGradient: isDark 
            ? ['rgba(139, 154, 238, 0.8)', 'rgba(139, 154, 238, 0.2)']
            : ['rgba(102, 126, 234, 0.8)', 'rgba(102, 126, 234, 0.2)'],
        successGradient: isDark
            ? ['rgba(52, 211, 153, 0.8)', 'rgba(52, 211, 153, 0.2)']
            : ['rgba(16, 185, 129, 0.8)', 'rgba(16, 185, 129, 0.2)'],
        warningGradient: isDark
            ? ['rgba(251, 191, 36, 0.8)', 'rgba(251, 191, 36, 0.2)']
            : ['rgba(245, 158, 11, 0.8)', 'rgba(245, 158, 11, 0.2)']
    };
}

function updateChartTheme(chartInstance, theme) {
    if (!chartInstance || !chartInstance.options) return;
    
    const colors = getChartColors(theme);
    
    // Update chart options
    if (chartInstance.options.scales) {
        // Update x-axis
        if (chartInstance.options.scales.x) {
            chartInstance.options.scales.x.ticks = chartInstance.options.scales.x.ticks || {};
            chartInstance.options.scales.x.ticks.color = colors.textColor;
            chartInstance.options.scales.x.grid = chartInstance.options.scales.x.grid || {};
            chartInstance.options.scales.x.grid.color = colors.gridColor;
            
            // Update axis title if exists
            if (chartInstance.options.scales.x.title) {
                chartInstance.options.scales.x.title.color = colors.textColor;
            }
        }
        
        // Update y-axis
        if (chartInstance.options.scales.y) {
            chartInstance.options.scales.y.ticks = chartInstance.options.scales.y.ticks || {};
            chartInstance.options.scales.y.ticks.color = colors.textColor;
            chartInstance.options.scales.y.grid = chartInstance.options.scales.y.grid || {};
            chartInstance.options.scales.y.grid.color = colors.gridColor;
            
            // Update axis title if exists
            if (chartInstance.options.scales.y.title) {
                chartInstance.options.scales.y.title.color = colors.textColor;
            }
        }
    }
    
    // Update legend
    if (chartInstance.options.plugins && chartInstance.options.plugins.legend) {
        chartInstance.options.plugins.legend.labels = chartInstance.options.plugins.legend.labels || {};
        chartInstance.options.plugins.legend.labels.color = colors.textColor;
    }
    
    // Update tooltip
    if (chartInstance.options.plugins && chartInstance.options.plugins.tooltip) {
        chartInstance.options.plugins.tooltip.backgroundColor = theme === 'dark' ? '#22263a' : '#ffffff';
        chartInstance.options.plugins.tooltip.titleColor = colors.textColor;
        chartInstance.options.plugins.tooltip.bodyColor = colors.textSecondary;
        chartInstance.options.plugins.tooltip.borderColor = colors.gridColor;
        chartInstance.options.plugins.tooltip.borderWidth = 1;
    }
    
    // Update the chart
    chartInstance.update();
}

function updateAllChartsTheme(theme) {
    // Update all Chart.js instances
    if (window.Chart && window.Chart.instances) {
        Object.values(window.Chart.instances).forEach(chart => {
            updateChartTheme(chart, theme);
        });
    }
    
    // Update dashboard charts if they exist
    if (window.dashboardCharts) {
        Object.values(window.dashboardCharts).forEach(chart => {
            updateChartTheme(chart, theme);
        });
    }
}

// Enhanced setTheme function with chart support
function setThemeWithCharts(theme, animate = true) {
    if (animate) {
        // Add theme switching animation
        document.body.classList.add('theme-switching');
        
        // Set theme after a brief delay for smooth transition
        setTimeout(() => {
            document.documentElement.setAttribute('data-theme', theme);
            localStorage.setItem('theme', theme);
            
            // Update meta theme-color for mobile browsers
            updateMetaThemeColor(theme);
            
            // Update tooltip text
            updateThemeToggleTooltip(theme);
            
            // Update all charts
            updateAllChartsTheme(theme);
            
            // Remove animation class
            setTimeout(() => {
                document.body.classList.remove('theme-switching');
            }, 500);
        }, 50);
    } else {
        // Set theme immediately without animation
        document.documentElement.setAttribute('data-theme', theme);
        localStorage.setItem('theme', theme);
        updateMetaThemeColor(theme);
        updateThemeToggleTooltip(theme);
        updateAllChartsTheme(theme);
    }
}

// Override the original setTheme function
const originalSetTheme = setTheme;
setTheme = setThemeWithCharts;

// Export chart utilities
window.CVIntelligence.getChartColors = getChartColors;
window.CVIntelligence.updateChartTheme = updateChartTheme;
window.CVIntelligence.updateAllChartsTheme = updateAllChartsTheme;


// Theme-aware color helper for dynamic content
function getThemeAwareColors() {
    const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
    
    return {
        // Career stage colors
        completed: {
            borderColor: isDark ? '#34d399' : '#10b981',
            bgColor: isDark ? 'rgba(52, 211, 153, 0.15)' : '#ecfdf5',
            textColor: isDark ? '#34d399' : '#065f46',
            iconColor: isDark ? '#34d399' : '#10b981'
        },
        current: {
            borderColor: isDark ? '#8b9aee' : '#3b82f6',
            bgColor: isDark ? 'rgba(139, 154, 238, 0.15)' : '#eff6ff',
            textColor: isDark ? '#8b9aee' : '#1e40af',
            iconColor: isDark ? '#8b9aee' : '#3b82f6'
        },
        future: {
            borderColor: isDark ? '#fbbf24' : '#f59e0b',
            bgColor: isDark ? 'rgba(251, 191, 36, 0.15)' : '#fffbeb',
            textColor: isDark ? '#fbbf24' : '#92400e',
            iconColor: isDark ? '#fbbf24' : '#f59e0b'
        },
        leadership: {
            borderColor: isDark ? '#34d399' : '#059669',
            bgColor: isDark ? 'rgba(52, 211, 153, 0.2)' : '#d1fae5',
            textColor: isDark ? '#34d399' : '#047857',
            iconColor: isDark ? '#34d399' : '#059669'
        },
        // Text colors
        textPrimary: isDark ? '#f9fafb' : '#1a1a1a',
        textSecondary: isDark ? '#d1d5db' : '#6b7280',
        textTertiary: isDark ? '#9ca3af' : '#9ca3af',
        // Background colors
        cardBg: isDark ? 'linear-gradient(135deg, #1a1d2e 0%, #22263a 100%)' : 'white',
        surfaceBg: isDark ? '#1a1d2e' : '#ffffff',
        // Border colors
        borderColor: isDark ? 'rgba(255, 255, 255, 0.1)' : 'rgba(0, 0, 0, 0.06)'
    };
}

// Export for global use
window.CVIntelligence.getThemeAwareColors = getThemeAwareColors;


// ========================================
// BRAND COLOR MAPPING FOR COMPANY CARDS
// Dark-Mode-Safe Variants (Brightened)
// ========================================

const companyBrandColors = {
    'Netflix': '#FF4D4D',
    'Meta': '#4C8DFF',
    'Google': '#5A9CFF',
    'Salesforce': '#3EC9FF',
    'Microsoft': '#4DB2FF',
    'Amazon': '#FFB020',
    'Adobe': '#FF3B3B',
    'Oracle': '#FF2E2E',
    'IBM': '#5F8DFF',
    'Accenture': '#C77DFF',
    'Spotify': '#1ED760',
    'Uber': '#E5E5E5',
    'Airbnb': '#FF5A5F',
    'Apple': '#D1D5DB',
    'Twitter': '#1DA1F2',
    'LinkedIn': '#0A66C2'
};

// Apply brand colors to company cards on page load
document.addEventListener('DOMContentLoaded', function() {
    applyCompanyBrandColors();
});

// Also apply when content is dynamically loaded
const observer = new MutationObserver(function(mutations) {
    mutations.forEach(function(mutation) {
        if (mutation.addedNodes.length) {
            applyCompanyBrandColors();
        }
    });
});

// Observe the document for changes
observer.observe(document.body, {
    childList: true,
    subtree: true
});

function applyCompanyBrandColors() {
    // Find all company cards (including comparison/match cards and insight cards)
    const companyCards = document.querySelectorAll(
        '.company-card, .company-card.professional-card, .comparison-card, .match-card, .company-comparison-card, .company-insight-card'
    );
    
    companyCards.forEach(card => {
        // Skip if already processed
        if (card.hasAttribute('data-company')) {
            return;
        }
        
        // Find company name element (try multiple selectors)
        const companyNameElement = card.querySelector(
            '.company-name, .company-name-professional, .name, h3, h4, h5'
        );
        
        if (companyNameElement) {
            const companyName = companyNameElement.textContent.trim();
            
            // Check if company exists in our brand colors map
            if (companyBrandColors[companyName]) {
                // Set data-company attribute for CSS targeting
                card.setAttribute('data-company', companyName);
                
                // Set CSS variable for dynamic color
                card.style.setProperty('--brand-color', companyBrandColors[companyName]);
                
                console.log(`Applied brand color for ${companyName}: ${companyBrandColors[companyName]}`);
            }
        }
    });
}

// Export for use in other scripts if needed
if (typeof module !== 'undefined' && module.exports) {
    module.exports = { companyBrandColors, applyCompanyBrandColors };
}
