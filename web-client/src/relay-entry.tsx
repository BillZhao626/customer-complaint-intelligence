import React from 'react';
import { createRoot } from 'react-dom/client';
import Product from './p5b5';
import { CustomerChat, RoleWorkspace, StaffDesk } from './p7-m2-chat';
import { Insights, Classification } from './research';
import { ChatInsights } from './p7-m2-chat-insights';
import { ImportSaved } from './saved-mail-import';
import './p5b5.css';
import './p5b5r2.css';
import './p5b7.css';
import './research.css';
import './portfolio-demo.css';

function StaffProduct() {
  return <Product r2 b7 historicalStudy controlledLive importControl={<ImportSaved/>}
    chatPage={showConversation => <StaffDesk showConversation={showConversation}/>}
    qualityPage={<><div className="portfolio-case-link"><a href="/portfolio/yoga">查看瑜伽垫异味案例 · 两份保存回复 ↗</a></div><Classification/></>}
    researchPages={{
      insights: <Insights defaultSource="b8-r5-audited" chatOverview={<ChatInsights/>}/>,
      classification: <Classification/>,
    }}/>;
}

const route = location.pathname.replace(/\/$/, '');
const root = createRoot(document.getElementById('root')!);
root.render(route === '/customer' ? <CustomerChat/> :
  <RoleWorkspace role={route === '/management' ? 'management' : 'staff'} staff={<StaffProduct/>}/>);
